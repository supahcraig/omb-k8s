"""
Whether the in-cluster Prometheus is really scraping each benchmark target.

Saving a scrape config only proves it was stored. This asks Prometheus for its
active scrape targets and groups them by the omb_target label, so the Targets
page can show a tick only when metrics are actually arriving.
"""
import logging
from typing import Optional

import httpx

from services.scrape_config import TARGET_LABEL

logger = logging.getLogger(__name__)


def summarize_scrape_health(active_targets: list[dict]) -> dict[str, dict]:
    """Group Prometheus active targets by omb_target: {name: {"up", "down", "error"}}.

    An endpoint Prometheus has not scraped yet (health "unknown") counts as
    neither up nor down.
    """
    summary: dict[str, dict] = {}
    for target in active_targets:
        name = (target.get("labels") or {}).get(TARGET_LABEL)
        if not name:
            continue
        entry = summary.setdefault(name, {"up": 0, "down": 0, "error": None})
        health = target.get("health")
        if health == "up":
            entry["up"] += 1
        elif health == "down":
            entry["down"] += 1
            entry["error"] = entry["error"] or (target.get("lastError") or None)
    return summary


def scrape_state(has_config: bool, health: Optional[dict]) -> str:
    """One word for the Targets list: none, pending, up, partial or down."""
    if not has_config:
        return "none"
    if not health or (health["up"] == 0 and health["down"] == 0):
        return "pending"  # saved, but Prometheus has not loaded or scraped it yet
    if health["down"] == 0:
        return "up"
    return "partial" if health["up"] else "down"


async def fetch_active_scrape_targets() -> Optional[list[dict]]:
    """Prometheus' active scrape targets, or None when it cannot be reached."""
    from config import settings

    url = (
        f"http://omb-kube-prometheus-stack-prometheus"
        f".{settings.omb_namespace}.svc.cluster.local:9090/api/v1/targets"
    )
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, params={"state": "active"}, timeout=8.0)
        if resp.status_code != 200:
            return None
        return resp.json().get("data", {}).get("activeTargets", [])
    except Exception as exc:
        logger.debug("Could not read Prometheus scrape targets: %s", exc)
        return None
