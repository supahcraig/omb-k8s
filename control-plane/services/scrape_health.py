"""
Whether the in-cluster Prometheus is really scraping each benchmark target.

Saving a scrape config only proves it was stored. This asks Prometheus for its
active scrape targets and groups them by the omb_target label, so the Targets
page can show a tick only when metrics are actually arriving.
"""
import logging
import re
from datetime import datetime
from typing import Optional

import httpx

from services.scrape_config import TARGET_LABEL

logger = logging.getLogger(__name__)


# How long a changed scrape config may stay "pending" before the page shows
# whatever Prometheus says anyway (a reload that never comes must not hide an error forever).
PICKUP_TIMEOUT_SECONDS = 600


def _epoch(rfc3339: Optional[str]) -> Optional[float]:
    """Prometheus timestamp to epoch seconds; None for 'never' (year 1) or junk."""
    if not rfc3339 or rfc3339.startswith("0001-"):
        return None
    try:
        text = rfc3339.replace("Z", "+00:00")
        # Python reads at most microseconds; Prometheus sends nanoseconds.
        text = re.sub(r"(\.\d{6})\d+", r"\1", text)
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def summarize_scrape_health(active_targets: list[dict]) -> dict[str, dict]:
    """Group Prometheus active targets by omb_target.

    ``{name: {"up", "down", "error", "last_scrape"}}``. An endpoint Prometheus
    has not scraped yet (health "unknown") counts as neither up nor down.
    last_scrape is the oldest endpoint's last scrape in epoch seconds, or None
    if any endpoint has never been scraped.
    """
    summary: dict[str, dict] = {}
    scrapes: dict[str, list] = {}
    for target in active_targets:
        name = (target.get("labels") or {}).get(TARGET_LABEL)
        if not name:
            continue
        entry = summary.setdefault(name, {"up": 0, "down": 0, "error": None, "last_scrape": None})
        scrapes.setdefault(name, []).append(_epoch(target.get("lastScrape")))
        health = target.get("health")
        if health == "up":
            entry["up"] += 1
        elif health == "down":
            entry["down"] += 1
            entry["error"] = entry["error"] or (target.get("lastError") or None)
    for name, times in scrapes.items():
        summary[name]["last_scrape"] = None if None in times else min(times)
    return summary


def scrape_state(
    has_config: bool,
    health: Optional[dict],
    changed_at: Optional[float] = None,
    reloaded_at: Optional[float] = None,
    now: Optional[float] = None,
) -> str:
    """One word for the Targets list: none, pending, up, partial or down.

    After a change to the scrape config (changed_at), what Prometheus reports
    is about the old config until it has reloaded (reloaded_at) and scraped
    again, so the state is pending until then, for at most PICKUP_TIMEOUT_SECONDS.
    """
    if not has_config:
        return "none"
    if not health or (health["up"] == 0 and health["down"] == 0):
        return "pending"  # saved, but Prometheus has not loaded or scraped it yet
    if changed_at is not None and now is not None and now - changed_at < PICKUP_TIMEOUT_SECONDS:
        if reloaded_at is None or reloaded_at < changed_at:
            return "pending"
        if health.get("last_scrape") is None or health["last_scrape"] < reloaded_at:
            return "pending"
    if health["down"] == 0:
        return "up"
    return "partial" if health["up"] else "down"


def _prometheus_url() -> str:
    from config import settings

    return f"http://omb-kube-prometheus-stack-prometheus.{settings.omb_namespace}.svc.cluster.local:9090"


async def fetch_last_reload_time() -> Optional[float]:
    """Epoch seconds of Prometheus' last successful config reload, or None if unknown."""
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{_prometheus_url()}/api/v1/query",
                params={"query": "max(prometheus_config_last_reload_success_timestamp_seconds)"},
                timeout=8.0,
            )
        if resp.status_code != 200:
            return None
        result = resp.json().get("data", {}).get("result", [])
        return float(result[0]["value"][1]) if result else None
    except Exception as exc:
        logger.debug("Could not read Prometheus reload time: %s", exc)
        return None


async def fetch_active_scrape_targets() -> Optional[list[dict]]:
    """Prometheus' active scrape targets, or None when it cannot be reached."""
    url = f"{_prometheus_url()}/api/v1/targets"
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, params={"state": "active"}, timeout=8.0)
        if resp.status_code != 200:
            return None
        return resp.json().get("data", {}).get("activeTargets", [])
    except Exception as exc:
        logger.debug("Could not read Prometheus scrape targets: %s", exc)
        return None
