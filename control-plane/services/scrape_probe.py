"""
Fetch a target's metrics endpoints directly, the way Prometheus would.

Used by Test connection on a saved target. It answers at once whether the
address and credentials in the scrape config work, without waiting for
Prometheus to load the config and scrape.
"""
import logging
from typing import Optional

import httpx

from services import scrape_config

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 10.0


async def _http_get(url: str, auth: Optional[tuple], verify: bool):
    """One GET. Separate so tests can replace it."""
    async with httpx.AsyncClient(verify=verify) as client:
        return await client.get(url, auth=auth, timeout=_TIMEOUT_SECONDS)


def scrape_endpoints(target_id: int, stored: Optional[dict]) -> list[dict]:
    """The URLs Prometheus scrapes for this target: [{"url", "auth", "verify"}].

    Raises ScrapeConfigError for unusable BYOC YAML.
    """
    target = {"id": target_id, "name": "", "prometheus": stored}
    endpoints = []
    for job in scrape_config._target_jobs(target):
        scheme = job.get("scheme") or "http"
        path = job.get("metrics_path") or "/metrics"
        basic = job.get("basic_auth") or {}
        auth = (str(basic.get("username", "")), str(basic.get("password", ""))) if basic else None
        verify = not (job.get("tls_config") or {}).get("insecure_skip_verify", False)
        for static_config in job.get("static_configs") or []:
            for host in (static_config or {}).get("targets") or []:
                endpoints.append({"url": f"{scheme}://{host}{path}", "auth": auth, "verify": verify})
    return endpoints


async def _probe_one(endpoint: dict) -> Optional[str]:
    """None when the endpoint serves Redpanda metrics, else why not."""
    url = endpoint["url"]
    try:
        resp = await _http_get(url, endpoint["auth"], endpoint["verify"])
    except Exception as exc:
        return f"Could not fetch {url}: {exc or type(exc).__name__}"
    if resp.status_code in (401, 403):
        return (
            f"{url} rejected the credentials (HTTP {resp.status_code}). "
            "Check the username and password in the scrape config."
        )
    if resp.status_code != 200:
        return f"{url} answered HTTP {resp.status_code}."
    if "redpanda_" not in resp.text:
        return f"{url} answered, but with no Redpanda metrics. Check the address and metrics path."
    return None


async def probe_scrape(target_id: int, stored: Optional[dict]) -> dict:
    """``{"success": True | False | None, "message": str}``; None means no scrape config."""
    try:
        endpoints = scrape_endpoints(target_id, stored)
    except scrape_config.ScrapeConfigError as exc:
        return {"success": False, "message": str(exc)}
    if not endpoints:
        return {"success": None, "message": "Broker metrics are not set up for this target."}

    failures = [f for f in [await _probe_one(e) for e in endpoints] if f]
    if failures:
        return {"success": False, "message": " ".join(failures)}
    n = len(endpoints)
    return {
        "success": True,
        "message": f"Metrics endpoint{'s' if n != 1 else ''} answered with Redpanda metrics ({n} checked).",
    }
