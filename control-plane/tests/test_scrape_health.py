"""Whether Prometheus is really scraping each target, shown as a tick on the Targets list."""
import pytest

from services.scrape_health import summarize_scrape_health
from tests.conftest import cluster


def prom_target(omb_target, health, error=""):
    return {"labels": {"omb_target": omb_target, "job": "j"}, "health": health, "lastError": error}


def test_summary_counts_endpoints_per_target_and_keeps_an_error():
    summary = summarize_scrape_health([
        prom_target("alpha", "up"),
        prom_target("alpha", "up"),
        prom_target("beta", "up"),
        prom_target("beta", "down", "401 Unauthorized"),
        {"labels": {"job": "kubelet"}, "health": "up", "lastError": ""},
    ])

    assert summary == {
        "alpha": {"up": 2, "down": 0, "error": None},
        "beta": {"up": 1, "down": 1, "error": "401 Unauthorized"},
    }


def test_an_endpoint_not_scraped_yet_is_neither_up_nor_down():
    assert summarize_scrape_health([prom_target("alpha", "unknown")]) == {
        "alpha": {"up": 0, "down": 0, "error": None},
    }


SCRAPED = {"mode": "self-hosted", "scrape_targets": ["a:9644"]}


async def _health(client, monkeypatch, active_targets):
    import routers.targets

    async def fake_fetch():
        return active_targets

    monkeypatch.setattr(routers.targets, "fetch_active_scrape_targets", fake_fetch)
    return (await client.get("/api/targets/scrape-health")).json()


@pytest.mark.asyncio
async def test_each_target_gets_a_state(client, make_target, monkeypatch):
    none = await make_target("no-metrics")
    up = await make_target("alpha", prometheus=SCRAPED)
    down = await make_target("beta", prometheus={"mode": "self-hosted", "scrape_targets": ["b:9644"]})
    partial = await make_target("gamma", prometheus={"mode": "self-hosted", "scrape_targets": ["c:9644"]})
    pending = await make_target("delta", prometheus={"mode": "self-hosted", "scrape_targets": ["d:9644"]})

    body = await _health(client, monkeypatch, [
        prom_target("alpha", "up"),
        prom_target("beta", "down", "connection refused"),
        prom_target("gamma", "up"),
        prom_target("gamma", "down", "timeout"),
        prom_target("delta", "unknown"),
    ])

    assert body["available"] is True
    states = {int(k): v["state"] for k, v in body["targets"].items()}
    assert states == {
        none["id"]: "none", up["id"]: "up", down["id"]: "down",
        partial["id"]: "partial", pending["id"]: "pending",
    }
    assert body["targets"][str(down["id"])]["error"] == "connection refused"


@pytest.mark.asyncio
async def test_a_target_prometheus_has_not_picked_up_yet_is_pending(client, make_target, monkeypatch):
    alpha = await make_target("alpha", prometheus=SCRAPED)

    body = await _health(client, monkeypatch, [])

    assert body["targets"][str(alpha["id"])]["state"] == "pending"


@pytest.mark.asyncio
async def test_when_prometheus_cannot_be_asked_nothing_is_claimed(client, make_target, monkeypatch):
    alpha = await make_target("alpha", prometheus=SCRAPED)

    body = await _health(client, monkeypatch, None)

    assert body["available"] is False
    assert body["targets"][str(alpha["id"])]["state"] == "unknown"
