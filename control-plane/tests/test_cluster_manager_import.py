"""Part 2 of the cluster manager link: importing a cluster as a target, and refreshing it.

Every test that talks to the cluster manager uses the `cluster_manager` stand-in,
which fails the test if anything but a GET is sent.
"""
import json
import os
import sqlite3

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from tests.conftest import ClusterManagerStandIn

BASE = ClusterManagerStandIn.BASE

RUNNING = {
    "id": "c1", "name": "perf-3az", "state": "running", "kafka_nodeport": 31092,
    "zone": "us-east-1a", "definition": {"brokers": 3},
}
STOPPED = {
    "id": "c2", "name": "idle", "state": "stopped", "kafka_nodeport": 31093,
    "zone": None, "definition": {"brokers": 1},
}
CONNECTION = {
    "seed_brokers": "10.1.0.11:31092,10.1.0.12:31092",
    "scrape_targets": "10.1.0.21:9644,10.1.0.22:9644",
}

DRIVER = (
    "name: Kafka\n"
    "driverClass: io.openmessaging.benchmark.driver.kafka.KafkaBenchmarkDriver\n"
    "\n"
    "replicationFactor: 3\n"
    "reset: true\n"
    "\n"
    "commonConfig: |\n"
    "  bootstrap.servers={brokers}\n"
    "  security.protocol=PLAINTEXT\n"
    "\n"
    "producerConfig: |\n"
    "  acks=all\n"
)
RUN = {"workload_content": "name: w\n", "pool_id": "default"}
SWEEP = {
    "name": "sweep",
    "workload_parameter_axes": {"producerRate": [1000, 2000]},
    "workload_content": "name: w\nproducerRate: 1\n",
    "pool_id": "default",
}


@pytest.fixture
def stand_in(cluster_manager):
    """The stand-in with one running and one stopped cluster."""
    cluster_manager.responses["/api/clusters"] = [RUNNING, STOPPED]
    cluster_manager.responses["/api/clusters/c1/connection"] = dict(CONNECTION)
    return cluster_manager


@pytest_asyncio.fixture
async def linked(client):
    """Save the cluster manager address."""
    resp = await client.put("/api/settings", json={"cluster_manager_address": BASE})
    assert resp.status_code == 200, resp.text


async def import_target(client, cluster_id="c1", **changes):
    """Fetch the draft for a cluster and save it, as the Targets page does."""
    resp = await client.get(f"/api/targets/import/clusters/{cluster_id}/draft")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    body.update(changes)
    resp = await client.post("/api/targets", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def move_brokers(stand_in, seeds="10.1.0.31:31092,10.1.0.32:31092", scrape="10.1.0.41:9644"):
    """The cluster was brought down and up again: its pods have new addresses."""
    stand_in.responses["/api/clusters/c1/connection"] = {"seed_brokers": seeds, "scrape_targets": scrape}


# --- listing the cluster manager's clusters ---------------------------------


@pytest.mark.asyncio
async def test_listing_needs_an_address(client, stand_in):
    resp = await client.get("/api/targets/import/clusters")

    assert resp.status_code == 409
    assert "Cluster manager address" in resp.json()["detail"]
    assert stand_in.requests == []


@pytest.mark.asyncio
async def test_listing_marks_running_and_imported_clusters(client, stand_in, linked):
    target = await import_target(client)

    resp = await client.get("/api/targets/import/clusters")

    assert resp.status_code == 200, resp.text
    by_id = {c["id"]: c for c in resp.json()}
    assert by_id["c1"]["running"] is True
    assert by_id["c1"]["imported_as"] == {"id": target["id"], "name": "perf-3az"}
    assert by_id["c2"]["running"] is False
    assert by_id["c2"]["state"] == "stopped"
    assert by_id["c2"]["imported_as"] is None


@pytest.mark.asyncio
async def test_listing_reports_an_unreachable_cluster_manager(client, stand_in, linked):
    stand_in.fail = httpx.ConnectError("refused")

    resp = await client.get("/api/targets/import/clusters")

    assert resp.status_code == 502
    assert "refused" in resp.json()["detail"]


# --- the draft ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_draft_is_built_from_the_cluster_and_not_saved(client, stand_in, linked):
    resp = await client.get("/api/targets/import/clusters/c1/draft")

    assert resp.status_code == 200, resp.text
    draft = resp.json()
    assert draft["name"] == "perf-3az"
    assert draft["zones"] == ["us-east-1a"]
    assert draft["cluster"] == {
        "mode": "self-hosted", "bootstrap_servers": "10.1.0.11:31092,10.1.0.12:31092",
        "tls_enabled": False, "tls_skip_verify": False, "tls_ca_cert": None,
        "sasl_enabled": False, "sasl_mechanism": None, "sasl_username": None, "sasl_password": None,
    }
    assert draft["prometheus"]["mode"] == "self-hosted"
    assert draft["prometheus"]["scrape_targets"] == ["10.1.0.21:9644", "10.1.0.22:9644"]
    assert draft["source"]["kind"] == "cluster-manager"
    assert draft["source"]["cluster_id"] == "c1"
    assert draft["source"]["cluster_name"] == "perf-3az"
    assert draft["source"]["refreshed_at"]
    assert (await client.get("/api/targets")).json() == []


@pytest.mark.asyncio
async def test_draft_with_no_scrape_targets_and_no_zone(client, stand_in, linked):
    stand_in.responses["/api/clusters"] = [dict(RUNNING, zone=None)]
    stand_in.responses["/api/clusters/c1/connection"] = {"seed_brokers": "10.1.0.11:31092", "scrape_targets": ""}

    draft = (await client.get("/api/targets/import/clusters/c1/draft")).json()

    assert draft["zones"] == []
    assert draft["prometheus"]["scrape_targets"] == []
    assert draft["cluster"]["bootstrap_servers"] == "10.1.0.11:31092"


@pytest.mark.asyncio
async def test_draft_trims_the_comma_separated_lists(client, stand_in, linked):
    stand_in.responses["/api/clusters/c1/connection"] = {
        "seed_brokers": " 10.1.0.11:31092 , 10.1.0.12:31092 ,", "scrape_targets": "10.1.0.21:9644 ,, ",
    }

    draft = (await client.get("/api/targets/import/clusters/c1/draft")).json()

    assert draft["cluster"]["bootstrap_servers"] == "10.1.0.11:31092,10.1.0.12:31092"
    assert draft["prometheus"]["scrape_targets"] == ["10.1.0.21:9644"]


@pytest.mark.asyncio
@pytest.mark.parametrize("cluster_id, connection, words", [
    ("c2", None, "not running"),
    ("nope", None, "no longer"),
    ("c1", {"seed_brokers": "", "scrape_targets": ""}, "no seed brokers"),
])
async def test_draft_is_refused_for_a_cluster_that_cannot_be_used(client, stand_in, linked, cluster_id, connection, words):
    if connection is not None:
        stand_in.responses["/api/clusters/c1/connection"] = connection

    resp = await client.get(f"/api/targets/import/clusters/{cluster_id}/draft")

    assert resp.status_code == 409
    assert words in resp.json()["detail"]


# --- source on a target --------------------------------------------------------


@pytest.mark.asyncio
async def test_source_survives_create_update_and_read(client, stand_in, linked):
    target = await import_target(client)
    source = target["source"]
    assert source["cluster_id"] == "c1"

    body = {k: target[k] for k in ("name", "zones", "cluster", "prometheus", "source")}
    body["name"] = "renamed"
    updated = (await client.put(f"/api/targets/{target['id']}", json=body)).json()
    assert updated["source"] == source

    # A save that does not send source (an older page) keeps it.
    del body["source"]
    kept = (await client.put(f"/api/targets/{target['id']}", json=body)).json()
    assert kept["source"] == source

    read = (await client.get(f"/api/targets/{target['id']}")).json()
    assert read["source"] == source
    assert [t["source"] for t in (await client.get("/api/targets")).json()] == [source]


@pytest.mark.asyncio
async def test_a_target_made_by_hand_has_no_source(client, make_target):
    target = await make_target("by-hand")

    assert target["source"] is None
    resp = await client.post(f"/api/targets/{target['id']}/refresh")
    assert resp.status_code == 422


# --- refresh -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_refresh_replaces_only_brokers_scrape_targets_and_zones(client, stand_in, linked):
    target = await import_target(
        client,
        name="my name",
        cluster={"mode": "self-hosted", "bootstrap_servers": "10.1.0.11:31092,10.1.0.12:31092",
                 "tls_enabled": True, "tls_skip_verify": True,
                 "sasl_enabled": True, "sasl_mechanism": "PLAIN", "sasl_username": "u", "sasl_password": "p"},
    )
    move_brokers(stand_in)
    stand_in.responses["/api/clusters"] = [dict(RUNNING, zone="us-east-1b")]

    resp = await client.post(f"/api/targets/{target['id']}/refresh")

    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["refreshed"] is True
    assert {c["field"] for c in result["changes"]} == {"bootstrap_servers", "scrape_targets", "zones"}
    after = (await client.get(f"/api/targets/{target['id']}")).json()
    assert after["cluster"]["bootstrap_servers"] == "10.1.0.31:31092,10.1.0.32:31092"
    assert after["prometheus"]["scrape_targets"] == ["10.1.0.41:9644"]
    assert after["zones"] == ["us-east-1b"]
    assert after["name"] == "my name"
    assert after["cluster"]["tls_enabled"] is True
    assert after["cluster"]["tls_skip_verify"] is True
    assert after["cluster"]["sasl_enabled"] is True
    assert after["cluster"]["sasl_username"] == "u"
    assert after["cluster"]["sasl_password"] == "p"
    assert after["source"]["refreshed_at"] > target["source"]["refreshed_at"]
    # The new scrape targets reach Prometheus.
    assert "10.1.0.41:9644" in client.synced_scrape_yaml[-1]


@pytest.mark.asyncio
async def test_refresh_with_nothing_new_reports_no_changes(client, stand_in, linked):
    target = await import_target(client)

    result = (await client.post(f"/api/targets/{target['id']}/refresh")).json()

    assert result["refreshed"] is True
    assert result["changes"] == []


@pytest.mark.asyncio
async def test_refresh_keeps_typed_zones_when_the_cluster_has_none(client, stand_in, linked):
    stand_in.responses["/api/clusters"] = [dict(RUNNING, zone=None)]
    target = await import_target(client, zones=["use1-az1"])

    await client.post(f"/api/targets/{target['id']}/refresh")

    assert (await client.get(f"/api/targets/{target['id']}")).json()["zones"] == ["use1-az1"]


@pytest.mark.asyncio
async def test_refresh_keeps_scrape_targets_when_the_cluster_reports_none(client, stand_in, linked):
    target = await import_target(client)
    move_brokers(stand_in, scrape="")

    result = (await client.post(f"/api/targets/{target['id']}/refresh")).json()

    after = (await client.get(f"/api/targets/{target['id']}")).json()
    assert after["cluster"]["bootstrap_servers"] == "10.1.0.31:31092,10.1.0.32:31092"
    assert after["prometheus"]["scrape_targets"] == ["10.1.0.21:9644", "10.1.0.22:9644"]
    assert "scrape targets" in " ".join(result["notes"])


@pytest.mark.asyncio
async def test_refresh_leaves_byoc_scrape_config_alone(client, stand_in, linked):
    scrape_yaml = (
        "- job_name: mine\n  static_configs:\n    - targets: ['x:9644']\n"
    )
    target = await import_target(client, prometheus={"mode": "byoc", "scrape_yaml": scrape_yaml})
    move_brokers(stand_in)

    result = (await client.post(f"/api/targets/{target['id']}/refresh")).json()

    after = (await client.get(f"/api/targets/{target['id']}")).json()
    assert after["cluster"]["bootstrap_servers"] == "10.1.0.31:31092,10.1.0.32:31092"
    assert after["prometheus"]["mode"] == "byoc"
    assert after["prometheus"]["scrape_yaml"] == scrape_yaml
    assert "BYOC" in " ".join(result["notes"])


@pytest.mark.asyncio
@pytest.mark.parametrize("clusters, connection, words", [
    ([dict(RUNNING, state="stopped")], None, "not running"),
    ([STOPPED], None, "no longer"),
    ([RUNNING], {"seed_brokers": "", "scrape_targets": ""}, "no seed brokers"),
])
async def test_refresh_changes_nothing_when_the_cluster_cannot_be_used(client, stand_in, linked, clusters, connection, words):
    target = await import_target(client)
    stand_in.responses["/api/clusters"] = clusters
    if connection is not None:
        stand_in.responses["/api/clusters/c1/connection"] = connection

    resp = await client.post(f"/api/targets/{target['id']}/refresh")

    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["refreshed"] is False
    assert words in result["message"]
    after = (await client.get(f"/api/targets/{target['id']}")).json()
    assert after == target


@pytest.mark.asyncio
async def test_refresh_reports_an_unreachable_cluster_manager(client, stand_in, linked):
    target = await import_target(client)
    stand_in.fail = httpx.ConnectTimeout("slow")

    result = (await client.post(f"/api/targets/{target['id']}/refresh")).json()

    assert result["refreshed"] is False
    assert "timed out" in result["message"]


@pytest.mark.asyncio
async def test_refresh_without_an_address_changes_nothing(client, stand_in, linked):
    target = await import_target(client)
    await client.put("/api/settings", json={"cluster_manager_address": ""})

    result = (await client.post(f"/api/targets/{target['id']}/refresh")).json()

    assert result["refreshed"] is False
    assert "Cluster manager address" in result["message"]


# --- refresh when a run or sweep starts ----------------------------------------


async def start_run(client, target, brokers):
    body = dict(RUN, target_id=target["id"], driver_content=DRIVER.format(brokers=brokers))
    resp = await client.post("/api/runs", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_a_run_picks_up_new_broker_addresses_by_itself(client, stand_in, linked):
    target = await import_target(client)
    move_brokers(stand_in)

    run = await start_run(client, target, target["cluster"]["bootstrap_servers"])

    assert "bootstrap.servers=10.1.0.31:31092,10.1.0.32:31092\n" in run["driver_config"]
    assert "acks=all" in run["driver_config"]
    assert run["launch_warning"] is None
    after = (await client.get(f"/api/targets/{target['id']}")).json()
    assert after["prometheus"]["scrape_targets"] == ["10.1.0.41:9644"]


@pytest.mark.asyncio
async def test_a_run_keeps_brokers_typed_into_its_driver_yaml(client, stand_in, linked):
    target = await import_target(client)
    move_brokers(stand_in)

    run = await start_run(client, target, "my-proxy:9092")

    assert "bootstrap.servers=my-proxy:9092\n" in run["driver_config"]
    assert "my-proxy:9092" in run["launch_warning"]


@pytest.mark.asyncio
@pytest.mark.parametrize("break_it", ["refused", "timeout", "not-running", "garbage", "no-address"])
async def test_a_run_starts_normally_when_the_refresh_fails(client, stand_in, linked, break_it):
    target = await import_target(client)
    stored = target["cluster"]["bootstrap_servers"]
    if break_it == "refused":
        stand_in.fail = httpx.ConnectError("refused")
    elif break_it == "timeout":
        stand_in.fail = httpx.ReadTimeout("slow")
    elif break_it == "not-running":
        stand_in.responses["/api/clusters"] = [dict(RUNNING, state="stopping")]
    elif break_it == "garbage":
        stand_in.responses["/api/clusters"] = {"what": "this is not a list"}
    else:
        await client.put("/api/settings", json={"cluster_manager_address": ""})

    run = await start_run(client, target, stored)

    assert run["status"] == "pending"
    assert f"bootstrap.servers={stored}\n" in run["driver_config"]
    assert run["launch_warning"]
    assert (await client.get(f"/api/runs/{run['id']}")).json()["launch_warning"] == run["launch_warning"]
    assert (await client.get(f"/api/targets/{target['id']}")).json()["cluster"]["bootstrap_servers"] == stored


@pytest.mark.asyncio
async def test_a_run_starts_normally_when_the_refresh_raises_something_unexpected(client, stand_in, linked, monkeypatch):
    import services.cluster_manager

    async def _boom(*args, **kwargs):
        raise RuntimeError("unexpected")

    target = await import_target(client)
    monkeypatch.setattr(services.cluster_manager, "list_clusters", _boom)

    run = await start_run(client, target, target["cluster"]["bootstrap_servers"])

    assert run["status"] == "pending"
    assert run["launch_warning"]


@pytest.mark.asyncio
async def test_a_run_against_a_target_made_by_hand_never_calls_the_cluster_manager(client, stand_in, linked, make_target):
    target = await make_target("by-hand")

    run = await start_run(client, target, "10.0.0.1:9092")

    assert stand_in.requests == []
    assert run["launch_warning"] is None
    assert "bootstrap.servers=10.0.0.1:9092\n" in run["driver_config"]


@pytest.mark.asyncio
async def test_a_sweep_refreshes_once_and_every_run_gets_the_new_brokers(client, stand_in, linked):
    target = await import_target(client)
    move_brokers(stand_in)
    stand_in.requests.clear()
    body = dict(SWEEP, target_id=target["id"],
                driver_base_content=DRIVER.format(brokers=target["cluster"]["bootstrap_servers"]))

    resp = await client.post("/api/sweeps", json=body)

    assert resp.status_code == 201, resp.text
    connection_calls = [r for r in stand_in.requests if r[1].endswith("/connection")]
    runs = (await client.get("/api/runs")).json()
    assert len(runs) == 2
    for run in runs:
        full = (await client.get(f"/api/runs/{run['id']}")).json()
        assert "10.1.0.31:31092,10.1.0.32:31092" in full["driver_config"]
        assert full["launch_warning"] is None
    assert len(connection_calls) == 1


@pytest.mark.asyncio
async def test_a_sweep_starts_normally_when_the_refresh_fails(client, stand_in, linked):
    target = await import_target(client)
    stand_in.fail = httpx.ConnectError("refused")
    body = dict(SWEEP, target_id=target["id"],
                driver_base_content=DRIVER.format(brokers=target["cluster"]["bootstrap_servers"]))

    resp = await client.post("/api/sweeps", json=body)

    assert resp.status_code == 201, resp.text
    runs = (await client.get("/api/runs")).json()
    assert len(runs) == 2
    for run in runs:
        full = (await client.get(f"/api/runs/{run['id']}")).json()
        assert full["launch_warning"]


# --- zones: one or three, and older cluster managers ---------------------------
#
# The cluster manager now sends `zones` (one entry, three, or none while the
# cluster holds no machines) and keeps `zone` for older callers: the zone of a
# one-zone cluster, null for a three-zone one. RUNNING above has no `zones` key,
# as an older cluster manager answers.

ONE_ZONE = dict(RUNNING, zones=["us-east-1a"], zone="us-east-1a")
THREE_ZONES = dict(RUNNING, zones=["us-east-1a", "us-east-1b", "us-east-1c"], zone=None)


@pytest.mark.asyncio
@pytest.mark.parametrize("cluster, zones", [
    (ONE_ZONE, ["us-east-1a"]),
    (THREE_ZONES, ["us-east-1a", "us-east-1b", "us-east-1c"]),
    (RUNNING, ["us-east-1a"]),                      # no `zones` key: falls back to `zone`
    (dict(RUNNING, zone=None), []),                 # older, and no zone either
    (dict(RUNNING, zones=[], zone=None), []),       # holds no machines
])
async def test_listing_shows_every_zone(client, stand_in, linked, cluster, zones):
    stand_in.responses["/api/clusters"] = [cluster]

    listed = (await client.get("/api/targets/import/clusters")).json()

    assert listed[0]["zones"] == zones


@pytest.mark.asyncio
@pytest.mark.parametrize("cluster, zones", [
    (ONE_ZONE, ["us-east-1a"]),
    (THREE_ZONES, ["us-east-1a", "us-east-1b", "us-east-1c"]),
    (RUNNING, ["us-east-1a"]),
])
async def test_draft_takes_every_zone(client, stand_in, linked, cluster, zones):
    stand_in.responses["/api/clusters"] = [cluster]

    draft = (await client.get("/api/targets/import/clusters/c1/draft")).json()

    assert draft["zones"] == zones


@pytest.mark.asyncio
async def test_draft_ignores_zone_when_zones_is_present(client, stand_in, linked):
    # A cluster manager that sends both trusts `zones`, even if `zone` disagrees.
    stand_in.responses["/api/clusters"] = [dict(RUNNING, zones=["us-east-1b"], zone="us-east-1a")]

    draft = (await client.get("/api/targets/import/clusters/c1/draft")).json()

    assert draft["zones"] == ["us-east-1b"]


@pytest.mark.asyncio
async def test_importing_a_three_zone_cluster_gives_a_target_with_three_zones(client, stand_in, linked):
    stand_in.responses["/api/clusters"] = [THREE_ZONES]

    target = await import_target(client)

    assert target["zones"] == ["us-east-1a", "us-east-1b", "us-east-1c"]


@pytest.mark.asyncio
async def test_refresh_moves_a_one_zone_target_to_three_zones(client, stand_in, linked):
    stand_in.responses["/api/clusters"] = [ONE_ZONE]
    target = await import_target(client)
    stand_in.responses["/api/clusters"] = [THREE_ZONES]

    result = (await client.post(f"/api/targets/{target['id']}/refresh")).json()

    assert result["refreshed"] is True
    assert result["changes"] == [{
        "field": "zones", "before": ["us-east-1a"], "after": ["us-east-1a", "us-east-1b", "us-east-1c"],
    }]
    after = (await client.get(f"/api/targets/{target['id']}")).json()
    assert after["zones"] == ["us-east-1a", "us-east-1b", "us-east-1c"]


@pytest.mark.asyncio
async def test_refresh_of_a_three_zone_target_with_the_same_zones_changes_nothing(client, stand_in, linked):
    stand_in.responses["/api/clusters"] = [THREE_ZONES]
    target = await import_target(client)

    result = (await client.post(f"/api/targets/{target['id']}/refresh")).json()

    assert result["changes"] == []
    assert result["notes"] == []


@pytest.mark.asyncio
async def test_refresh_from_an_older_cluster_manager_falls_back_to_zone(client, stand_in, linked):
    stand_in.responses["/api/clusters"] = [THREE_ZONES]
    target = await import_target(client)
    stand_in.responses["/api/clusters"] = [dict(RUNNING, zone="us-east-1b")]   # no `zones` key

    result = (await client.post(f"/api/targets/{target['id']}/refresh")).json()

    assert {c["field"] for c in result["changes"]} == {"zones"}
    assert (await client.get(f"/api/targets/{target['id']}")).json()["zones"] == ["us-east-1b"]


@pytest.mark.asyncio
async def test_refresh_with_an_empty_zone_list_keeps_stored_zones_and_says_why(client, stand_in, linked):
    stand_in.responses["/api/clusters"] = [THREE_ZONES]
    target = await import_target(client)
    stand_in.responses["/api/clusters"] = [dict(RUNNING, zones=[], zone=None)]

    result = (await client.post(f"/api/targets/{target['id']}/refresh")).json()

    assert result["changes"] == []
    assert any("no zones" in note for note in result["notes"])
    assert (await client.get(f"/api/targets/{target['id']}")).json()["zones"] == [
        "us-east-1a", "us-east-1b", "us-east-1c",
    ]


# --- database startup ----------------------------------------------------------


@pytest.mark.asyncio
async def test_database_whose_targets_table_has_no_source_column_still_starts():
    import database

    await database.engine.dispose()
    path = os.environ["OMB_DB_PATH"]
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE targets (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            name VARCHAR NOT NULL UNIQUE,
            cluster TEXT NOT NULL,
            prometheus TEXT,
            zones TEXT,
            created_at DATETIME,
            updated_at DATETIME
        );
        INSERT INTO targets (id, name, cluster) VALUES (4, 'old', '{"mode": "self-hosted", "bootstrap_servers": "a:9092"}');
    """)
    con.commit()
    con.close()

    await database.init_db()

    async with database.AsyncSessionLocal() as session:
        cols = {r[1] for r in await session.execute(text("PRAGMA table_info(targets)"))}
        assert "source" in cols
        run_cols = {r[1] for r in await session.execute(text("PRAGMA table_info(runs)"))}
        assert "launch_warning" in run_cols
        row = (await session.execute(text("SELECT name, source FROM targets WHERE id = 4"))).one()
        assert tuple(row) == ("old", None)
    await database.engine.dispose()
