"""Whether Prometheus is really scraping each target, shown as a tick on the Targets list."""
import pytest

from services.scrape_health import summarize_scrape_health
from tests.conftest import cluster


def prom_target(omb_target, health, error="", last_scrape="2026-01-01T00:00:00Z"):
    return {
        "labels": {"omb_target": omb_target, "job": "j"}, "health": health,
        "lastError": error, "lastScrape": last_scrape,
    }


def test_summary_counts_endpoints_per_target_and_keeps_an_error():
    summary = summarize_scrape_health([
        prom_target("alpha", "up"),
        prom_target("alpha", "up"),
        prom_target("beta", "up"),
        prom_target("beta", "down", "401 Unauthorized"),
        {"labels": {"job": "kubelet"}, "health": "up", "lastError": ""},
    ])

    assert summary == {
        "alpha": {"up": 2, "down": 0, "error": None, "last_scrape": 1767225600.0},
        "beta": {"up": 1, "down": 1, "error": "401 Unauthorized", "last_scrape": 1767225600.0},
    }


def test_an_endpoint_not_scraped_yet_is_neither_up_nor_down():
    never = prom_target("alpha", "unknown", last_scrape="0001-01-01T00:00:00Z")

    assert summarize_scrape_health([never]) == {
        "alpha": {"up": 0, "down": 0, "error": None, "last_scrape": None},
    }


def test_last_scrape_is_the_oldest_endpoint_and_reads_nanosecond_timestamps():
    summary = summarize_scrape_health([
        prom_target("alpha", "up", last_scrape="2026-01-01T00:00:30.123456789Z"),
        prom_target("alpha", "up", last_scrape="2026-01-01T00:00:10.5Z"),
    ])

    assert summary["alpha"]["last_scrape"] == 1767225610.5


SCRAPED = {"mode": "self-hosted", "scrape_targets": ["a:9644"]}


async def _health(client, monkeypatch, active_targets, reloaded_at=None):
    import routers.targets

    async def fake_fetch():
        return active_targets

    async def fake_reload():
        return reloaded_at

    monkeypatch.setattr(routers.targets, "fetch_active_scrape_targets", fake_fetch)
    monkeypatch.setattr(routers.targets, "fetch_last_reload_time", fake_reload)
    return (await client.get("/api/targets/scrape-health")).json()


@pytest.mark.asyncio
async def test_each_target_gets_a_state(client, make_target, monkeypatch):
    none = await make_target("no-metrics")
    up = await make_target("alpha", prometheus=SCRAPED)
    down = await make_target("beta", prometheus={"mode": "self-hosted", "scrape_targets": ["b:9644"]})
    partial = await make_target("gamma", prometheus={"mode": "self-hosted", "scrape_targets": ["c:9644"]})
    pending = await make_target("delta", prometheus={"mode": "self-hosted", "scrape_targets": ["d:9644"]})
    # As after a restart: these were saved long ago, so nothing is waiting on a reload.
    import services.scrape_config
    services.scrape_config.reset_change_tracking()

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


# --- After a save, Prometheus keeps reporting the old config for a minute or two ---

T0 = 1_800_000_000.0  # when the scrape config was changed


def _iso(epoch):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def _edit_scrape_config(client, db, monkeypatch, make_target, when=T0):
    """A target saved before the control plane started watching, then edited at `when`."""
    import services.scrape_config as sc

    alpha = await make_target("alpha", prometheus=SCRAPED)
    sc.reset_change_tracking()
    await sc.sync_scrape_secret_from_db(db)  # baseline, like the startup sync
    monkeypatch.setattr(sc, "_now", lambda: when)
    await client.put(f"/api/targets/{alpha['id']}", json={
        "name": "alpha", "cluster": cluster(), "prometheus": {"mode": "self-hosted", "scrape_targets": ["new:9644"]},
    })
    return alpha


async def _state(client, monkeypatch, alpha, now, active, reloaded_at):
    import routers.targets
    monkeypatch.setattr(routers.targets, "_now", lambda: now)
    body = await _health(client, monkeypatch, active, reloaded_at)
    return body["targets"][str(alpha["id"])]["state"]


@pytest.mark.asyncio
async def test_an_old_failure_is_not_shown_until_prometheus_has_reloaded(client, db, make_target, monkeypatch):
    alpha = await _edit_scrape_config(client, db, monkeypatch, make_target)
    stale = [prom_target("alpha", "down", "401 Unauthorized", last_scrape=_iso(T0 + 60))]

    assert await _state(client, monkeypatch, alpha, T0 + 70, stale, reloaded_at=T0 - 3600) == "pending"


@pytest.mark.asyncio
async def test_an_old_success_is_not_shown_either(client, db, make_target, monkeypatch):
    alpha = await _edit_scrape_config(client, db, monkeypatch, make_target)
    stale = [prom_target("alpha", "up", last_scrape=_iso(T0 + 60))]

    assert await _state(client, monkeypatch, alpha, T0 + 70, stale, reloaded_at=None) == "pending"


@pytest.mark.asyncio
async def test_still_waiting_after_the_reload_until_the_next_scrape(client, db, make_target, monkeypatch):
    alpha = await _edit_scrape_config(client, db, monkeypatch, make_target)
    scraped_before_reload = [prom_target("alpha", "down", "401", last_scrape=_iso(T0 + 100))]

    assert await _state(client, monkeypatch, alpha, T0 + 115, scraped_before_reload, reloaded_at=T0 + 110) == "pending"


@pytest.mark.asyncio
async def test_the_result_is_shown_once_scraped_with_the_new_config(client, db, make_target, monkeypatch):
    alpha = await _edit_scrape_config(client, db, monkeypatch, make_target)
    fresh = [prom_target("alpha", "up", last_scrape=_iso(T0 + 130))]

    assert await _state(client, monkeypatch, alpha, T0 + 135, fresh, reloaded_at=T0 + 110) == "up"


@pytest.mark.asyncio
async def test_waiting_gives_up_after_ten_minutes_and_shows_what_prometheus_says(client, db, make_target, monkeypatch):
    alpha = await _edit_scrape_config(client, db, monkeypatch, make_target)
    stale = [prom_target("alpha", "down", "401 Unauthorized", last_scrape=_iso(T0 + 60))]

    assert await _state(client, monkeypatch, alpha, T0 + 601, stale, reloaded_at=T0 - 3600) == "down"


@pytest.mark.asyncio
async def test_a_save_that_leaves_the_scrape_config_alone_does_not_start_a_wait(client, db, make_target, monkeypatch):
    import services.scrape_config as sc

    alpha = await make_target("alpha", prometheus=SCRAPED)
    sc.reset_change_tracking()
    await sc.sync_scrape_secret_from_db(db)
    monkeypatch.setattr(sc, "_now", lambda: T0)
    await client.put(f"/api/targets/{alpha['id']}", json={
        "name": "alpha", "zones": ["us-east-1a"], "cluster": cluster("moved:9092"), "prometheus": SCRAPED,
    })
    current = [prom_target("alpha", "down", "401 Unauthorized", last_scrape=_iso(T0 - 20))]

    assert await _state(client, monkeypatch, alpha, T0 + 10, current, reloaded_at=T0 - 3600) == "down"


@pytest.mark.asyncio
async def test_changing_one_target_does_not_hide_another_targets_status(client, db, make_target, monkeypatch):
    beta = await make_target("beta", prometheus={"mode": "self-hosted", "scrape_targets": ["b:9644"]})
    await _edit_scrape_config(client, db, monkeypatch, make_target)
    active = [prom_target("beta", "up", last_scrape=_iso(T0 - 20)), prom_target("alpha", "up", last_scrape=_iso(T0 - 20))]

    assert await _state(client, monkeypatch, beta, T0 + 10, active, reloaded_at=T0 - 3600) == "up"
