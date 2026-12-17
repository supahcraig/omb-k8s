"""Which target a run or sweep uses, and that everything downstream follows the run's own target."""
import sys
import types

import pytest
from sqlalchemy import text

from tests.conftest import cluster

RUN = {"driver_content": "name: d\nreset: true\n", "workload_content": "name: w\n", "pool_id": "default"}
SWEEP = {
    "name": "sweep",
    "workload_parameter_axes": {"producerRate": [1000, 2000]},
    "workload_content": "name: w\nproducerRate: 1\n",
    "driver_base_content": "name: d\n",
    "pool_id": "default",
}


# ---------------------------------------------------------------------------
# target_id rules
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("path,body", [("/api/runs", RUN), ("/api/sweeps", SWEEP)])
async def test_rejected_when_there_are_no_targets(client, path, body):
    resp = await client.post(path, json=body)

    assert resp.status_code == 422
    assert "target" in resp.json()["detail"].lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("path,body", [("/api/runs", RUN), ("/api/sweeps", SWEEP)])
async def test_the_only_target_is_used_when_none_is_given(client, make_target, path, body):
    target = await make_target("alpha")

    resp = await client.post(path, json=body)

    assert resp.status_code == 201
    assert resp.json()["target_id"] == target["id"]
    assert resp.json()["target_name"] == "alpha"


@pytest.mark.asyncio
@pytest.mark.parametrize("path,body", [("/api/runs", RUN), ("/api/sweeps", SWEEP)])
async def test_rejected_when_none_is_given_and_there_are_several(client, make_target, path, body):
    await make_target("alpha")
    await make_target("beta")

    resp = await client.post(path, json=body)

    assert resp.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("path,body", [("/api/runs", RUN), ("/api/sweeps", SWEEP)])
async def test_the_given_target_is_used(client, make_target, path, body):
    await make_target("alpha")
    beta = await make_target("beta")

    resp = await client.post(path, json={**body, "target_id": beta["id"]})

    assert resp.status_code == 201
    assert resp.json()["target_name"] == "beta"


@pytest.mark.asyncio
@pytest.mark.parametrize("path,body", [("/api/runs", RUN), ("/api/sweeps", SWEEP)])
async def test_an_unknown_target_is_rejected(client, make_target, path, body):
    await make_target("alpha")

    resp = await client.post(path, json={**body, "target_id": 999})

    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_every_run_in_a_sweep_gets_the_sweeps_target(client, make_target):
    await make_target("alpha")
    beta = await make_target("beta")

    sweep = (await client.post("/api/sweeps", json={**SWEEP, "target_id": beta["id"]})).json()
    runs = (await client.get(f"/api/sweeps/{sweep['id']}/runs")).json()

    assert len(runs) == 2
    assert {(r["target_id"], r["target_name"]) for r in runs} == {(beta["id"], "beta")}


# ---------------------------------------------------------------------------
# History keeps the name it was created with
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_history_keeps_the_name_after_rename_and_delete(client, make_target, db):
    target = await make_target("alpha")
    run = (await client.post("/api/runs", json=RUN)).json()
    sweep = (await client.post("/api/sweeps", json=SWEEP)).json()
    await db.execute(text("UPDATE runs SET status = 'completed'"))
    await db.execute(text("UPDATE sweeps SET status = 'completed'"))
    await db.commit()

    await client.put(f"/api/targets/{target['id']}", json={"name": "renamed", "cluster": cluster()})
    assert (await client.get(f"/api/runs/{run['id']}")).json()["target_name"] == "alpha"

    assert (await client.delete(f"/api/targets/{target['id']}")).status_code == 204
    assert (await client.get(f"/api/runs/{run['id']}")).json()["target_name"] == "alpha"
    assert (await client.get(f"/api/sweeps/{sweep['id']}")).json()["target_name"] == "alpha"
    listed = {r["id"]: r for r in (await client.get("/api/runs")).json()}
    assert listed[run["id"]]["target_name"] == "alpha"
    timeline = {r["id"]: r for r in (await client.get("/api/runs/timeline")).json()}
    assert timeline[run["id"]]["target_name"] == "alpha"


@pytest.mark.asyncio
async def test_runs_from_before_targets_have_no_target(client, db):
    await db.execute(text("INSERT INTO runs (id, name, status) VALUES (7, 'old', 'completed')"))
    await db.commit()

    run = (await client.get("/api/runs/7")).json()

    assert run["target_id"] is None
    assert run["target_name"] is None


# ---------------------------------------------------------------------------
# Topic cleanup and the broker probe follow the run's own target
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_admin(monkeypatch):
    """Stand in for aiokafka's admin client and record what each instance did."""
    made = []

    class FakeAdmin:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.deleted = None
            made.append(self)

        async def start(self):
            return None

        async def list_topics(self):
            return ["omb-r1-abc-0000", "omb-r2-def-0000", "omb-r20-zzz-0000", "customer-orders"]

        async def delete_topics(self, topics, timeout_ms=None):
            self.deleted = list(topics)

        async def close(self):
            return None

    module = types.ModuleType("aiokafka.admin")
    module.AIOKafkaAdminClient = FakeAdmin
    monkeypatch.setitem(sys.modules, "aiokafka.admin", module)
    return made


@pytest.mark.asyncio
async def test_topic_cleanup_connects_to_the_runs_own_target(client, make_target, fake_admin):
    from routers.runs import _delete_run_topics

    alpha = await make_target("alpha", cluster=cluster("alpha-broker:9092"))
    beta = await make_target("beta", cluster=cluster("beta-broker:9092"))
    run_a = (await client.post("/api/runs", json={**RUN, "target_id": alpha["id"]})).json()
    run_b = (await client.post("/api/runs", json={**RUN, "target_id": beta["id"]})).json()

    await _delete_run_topics(run_b["id"])
    await _delete_run_topics(run_a["id"])

    assert [a.kwargs["bootstrap_servers"] for a in fake_admin] == ["beta-broker:9092", "alpha-broker:9092"]
    assert fake_admin[0].deleted == [f"omb-r{run_b['id']}-def-0000"]
    assert fake_admin[1].deleted == [f"omb-r{run_a['id']}-abc-0000"]


@pytest.mark.asyncio
async def test_topic_cleanup_touches_nothing_when_the_run_has_no_target(client, make_target, db, fake_admin):
    from routers.runs import _delete_run_topics

    # A target exists, but this run predates targets. It must not be used as a fallback.
    await make_target("alpha", cluster=cluster("alpha-broker:9092"))
    await db.execute(text("INSERT INTO runs (id, name, status) VALUES (1, 'old', 'completed')"))
    await db.commit()

    await _delete_run_topics(1)

    assert fake_admin == []


@pytest.mark.asyncio
async def test_topic_cleanup_touches_nothing_when_the_target_was_deleted(client, make_target, db, fake_admin):
    from routers.runs import _delete_run_topics

    alpha = await make_target("alpha", cluster=cluster("alpha-broker:9092"))
    await make_target("beta", cluster=cluster("beta-broker:9092"))
    run = (await client.post("/api/runs", json={**RUN, "target_id": alpha["id"]})).json()
    await db.execute(text("UPDATE runs SET status = 'completed'"))
    await db.commit()
    await client.delete(f"/api/targets/{alpha['id']}")

    await _delete_run_topics(run["id"])

    assert fake_admin == []


@pytest.mark.asyncio
async def test_broker_probe_targets_come_from_the_runs_own_target(client, make_target):
    from routers.runs import _load_broker_targets

    alpha = await make_target("alpha", prometheus={"mode": "self-hosted", "scrape_targets": ["a1:9644", "a2:9644"]})
    beta = await make_target("beta", prometheus={
        "mode": "byoc",
        "scrape_yaml": "job_name: cloud\nstatic_configs:\n  - targets: ['b1:443']\n",
    })
    gamma = await make_target("gamma")
    run_a = (await client.post("/api/runs", json={**RUN, "target_id": alpha["id"]})).json()
    run_b = (await client.post("/api/runs", json={**RUN, "target_id": beta["id"]})).json()
    run_c = (await client.post("/api/runs", json={**RUN, "target_id": gamma["id"]})).json()

    assert await _load_broker_targets(run_a["id"]) == ["a1:9644", "a2:9644"]
    assert await _load_broker_targets(run_b["id"]) == ["b1:443"]
    assert await _load_broker_targets(run_c["id"]) == []
