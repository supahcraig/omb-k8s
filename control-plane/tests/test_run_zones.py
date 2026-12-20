"""Where a run's workers were, and where its cluster was, recorded when the run starts.

Two snapshots per run: the target's zones and the distinct zones of the worker
pods the run uses. They are labels only: capturing them must never fail or
delay a run, and a run whose zones could not be read shows "unknown".
"""
import asyncio
import json
import os
import sqlite3
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import text

ZONE = "topology.kubernetes.io/zone"
NODES = {"node-a": "us-east-1a", "node-b": "us-east-1b", "node-c": "us-east-1c"}


def _pod(name, node):
    return SimpleNamespace(metadata=SimpleNamespace(name=name), spec=SimpleNamespace(node_name=node))


def _node(name, zone):
    labels = {ZONE: zone} if zone else {}
    return SimpleNamespace(metadata=SimpleNamespace(name=name, labels=labels))


class FakeCoreApi:
    """The two Kubernetes reads the capture makes: pods in the namespace, and nodes."""

    def __init__(self, pods, nodes=NODES, fail_nodes=False, fail_pods=False, slow=0.0):
        self.pods = pods
        self.nodes = nodes
        self.fail_nodes = fail_nodes
        self.fail_pods = fail_pods
        self.slow = slow

    def list_namespaced_pod(self, namespace, **kwargs):
        if self.slow:
            time.sleep(self.slow)
        if self.fail_pods:
            raise RuntimeError("403 Forbidden: pods is forbidden")
        return SimpleNamespace(items=self.pods)

    def list_node(self, **kwargs):
        if self.fail_nodes:
            raise RuntimeError("403 Forbidden: nodes is forbidden")
        return SimpleNamespace(items=[_node(n, z) for n, z in self.nodes.items()])


def _pool(pool_id="default", sts="omb-worker", replicas=3):
    from models import WorkerPool

    return WorkerPool(id=pool_id, name=pool_id, statefulset_name=sts, service_name=sts,
                      replicas=replicas, status="in_use")


EVERY_POD = [
    _pod("omb-worker-0", "node-a"),
    _pod("omb-worker-1", "node-a"),
    _pod("omb-worker-2", "node-b"),
    _pod("omb-worker-pool-ab12cd34-0", "node-c"),
    _pod("omb-worker-pool-ab12cd34-1", "node-c"),
    _pod("omb-control-plane-557476f7b9-67sb5", "node-b"),
]


# --- which zones a pool's workers are in -------------------------------------


@pytest.mark.asyncio
async def test_worker_zones_of_the_default_pool():
    from services.run_zones import worker_zones

    zones = await worker_zones(FakeCoreApi(EVERY_POD), _pool(), "omb")

    assert zones == ["us-east-1a", "us-east-1b"]


@pytest.mark.asyncio
async def test_worker_zones_of_a_named_pool_count_only_its_own_pods():
    from services.run_zones import worker_zones

    pool = _pool("pool-ab12cd34", "omb-worker-pool-ab12cd34", replicas=2)

    zones = await worker_zones(FakeCoreApi(EVERY_POD), pool, "omb")

    assert zones == ["us-east-1c"]


@pytest.mark.asyncio
async def test_worker_zones_are_unknown_when_nodes_cannot_be_read():
    from services.run_zones import worker_zones

    assert await worker_zones(FakeCoreApi(EVERY_POD, fail_nodes=True), _pool(), "omb") is None


@pytest.mark.asyncio
async def test_worker_zones_are_unknown_when_pods_cannot_be_read():
    from services.run_zones import worker_zones

    assert await worker_zones(FakeCoreApi(EVERY_POD, fail_pods=True), _pool(), "omb") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("pods, nodes", [
    # omb-worker-2 is not there.
    (EVERY_POD[:2], NODES),
    # omb-worker-2's node has no zone label: a partial answer could claim one zone wrongly.
    (EVERY_POD, {"node-a": "us-east-1a", "node-b": None}),
    # omb-worker-2 has no node yet.
    (EVERY_POD[:2] + [_pod("omb-worker-2", None)], NODES),
])
async def test_worker_zones_are_unknown_when_any_worker_zone_is_unknown(pods, nodes):
    from services.run_zones import worker_zones

    assert await worker_zones(FakeCoreApi(pods, nodes=nodes), _pool(), "omb") is None


@pytest.mark.asyncio
async def test_worker_zones_are_unknown_for_a_pool_with_no_workers():
    from services.run_zones import worker_zones

    assert await worker_zones(FakeCoreApi(EVERY_POD), _pool(replicas=0), "omb") is None


# --- the snapshot written to the run -----------------------------------------


async def _run_row(target_id=None):
    import database
    from models import Run

    async with database.AsyncSessionLocal() as session:
        run = Run(name="r", status="running", target_id=target_id, target_name="t")
        session.add(run)
        await session.commit()
        return run.id


async def _target_row(zones):
    import database
    from models import Target

    async with database.AsyncSessionLocal() as session:
        target = Target(name=f"t-{len(zones or [])}", cluster=json.dumps({"mode": "self-hosted"}),
                        zones=json.dumps(zones) if zones is not None else None)
        session.add(target)
        await session.commit()
        return target.id


async def _stored(run_id):
    import database

    async with database.AsyncSessionLocal() as session:
        row = (await session.execute(
            text("SELECT target_zones, worker_zones FROM runs WHERE id = :id"), {"id": run_id}
        )).one()
    return tuple(json.loads(v) if v is not None else None for v in row)


@pytest.mark.asyncio
async def test_capture_stores_the_target_zones_and_the_worker_zones(db):
    from services.run_zones import capture_run_zones

    target_id = await _target_row(["us-east-1a", "us-east-1b", "us-east-1c"])
    run_id = await _run_row(target_id)

    await capture_run_zones(run_id, _pool(), "omb", core_api=FakeCoreApi(EVERY_POD))

    assert await _stored(run_id) == (["us-east-1a", "us-east-1b", "us-east-1c"], ["us-east-1a", "us-east-1b"])


@pytest.mark.asyncio
async def test_capture_reads_the_target_as_it_is_when_the_run_starts(db):
    """After the refresh at launch: the target row then holds the refreshed zones."""
    import database
    from models import Target
    from services.run_zones import capture_run_zones

    target_id = await _target_row(["us-east-1a"])
    run_id = await _run_row(target_id)
    async with database.AsyncSessionLocal() as session:
        (await session.get(Target, target_id)).zones = json.dumps(["us-east-1b"])
        await session.commit()

    await capture_run_zones(run_id, _pool(), "omb", core_api=FakeCoreApi(EVERY_POD))

    assert (await _stored(run_id))[0] == ["us-east-1b"]


@pytest.mark.asyncio
@pytest.mark.parametrize("zones", [None, []])
async def test_target_zones_are_unknown_when_the_target_has_none(db, zones):
    from services.run_zones import capture_run_zones

    run_id = await _run_row(await _target_row(zones))

    await capture_run_zones(run_id, _pool(), "omb", core_api=FakeCoreApi(EVERY_POD))

    assert await _stored(run_id) == (None, ["us-east-1a", "us-east-1b"])


@pytest.mark.asyncio
async def test_target_zones_are_unknown_when_the_target_was_deleted(db):
    from services.run_zones import capture_run_zones

    run_id = await _run_row(target_id=999)

    await capture_run_zones(run_id, _pool(), "omb", core_api=FakeCoreApi(EVERY_POD))

    assert (await _stored(run_id))[0] is None


@pytest.mark.asyncio
async def test_capture_keeps_target_zones_when_nodes_cannot_be_read(db):
    from services.run_zones import capture_run_zones

    run_id = await _run_row(await _target_row(["us-east-1a"]))

    await capture_run_zones(run_id, _pool(), "omb", core_api=FakeCoreApi(EVERY_POD, fail_nodes=True))

    assert await _stored(run_id) == (["us-east-1a"], None)


@pytest.mark.asyncio
async def test_capture_gives_up_on_slow_kubernetes_and_still_stores_target_zones(db, monkeypatch):
    import services.run_zones as run_zones

    monkeypatch.setattr(run_zones, "CAPTURE_SECONDS", 0.1)
    run_id = await _run_row(await _target_row(["us-east-1a"]))

    started = time.monotonic()
    await run_zones.capture_run_zones(run_id, _pool(), "omb", core_api=FakeCoreApi(EVERY_POD, slow=1.0))

    assert time.monotonic() - started < 0.9
    assert await _stored(run_id) == (["us-east-1a"], None)


@pytest.mark.asyncio
async def test_capture_never_raises(db, monkeypatch):
    import services.run_zones as run_zones

    async def broken(*args, **kwargs):
        raise RuntimeError("something unexpected")

    monkeypatch.setattr(run_zones, "_target_zones", broken)
    run_id = await _run_row()

    await run_zones.capture_run_zones(run_id, _pool(), "omb", core_api=FakeCoreApi(EVERY_POD))

    # One side failing leaves the other.
    assert await _stored(run_id) == (None, ["us-east-1a", "us-east-1b"])

    monkeypatch.setattr(run_zones, "_store", broken)
    await run_zones.capture_run_zones(run_id, _pool(), "omb", core_api=FakeCoreApi(EVERY_POD))


# --- the runner: capture happens once workers answer, and never holds the run up


class _Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, name):
        def record(*args, **kwargs):
            self.calls.append(name)
            return SimpleNamespace()
        return record


@pytest.fixture
def fake_kubernetes(monkeypatch):
    """Let OmbRunner.start run against nothing: every Kubernetes call is recorded."""
    import services.omb_runner as omb_runner

    rec = _Recorder()
    monkeypatch.setattr(omb_runner, "load_incluster_once", lambda: None)

    async def fake_run_sync(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(omb_runner, "run_sync", fake_run_sync)
    monkeypatch.setattr(omb_runner.k8s_client, "CoreV1Api",
                        lambda: SimpleNamespace(create_namespaced_config_map=rec("configmap")))
    monkeypatch.setattr(omb_runner.k8s_client, "BatchV1Api",
                        lambda: SimpleNamespace(create_namespaced_job=rec("job")))

    runner = omb_runner.OmbRunner()

    async def healthy(pool, namespace):
        rec.calls.append("probe")

    async def no_logs(run_id, job_name):
        return None

    monkeypatch.setattr(runner, "_probe_workers", healthy)
    monkeypatch.setattr(runner, "_stream_logs", no_logs)
    return runner, rec


@pytest.mark.asyncio
async def test_runner_captures_zones_after_the_workers_answer(db, fake_kubernetes, monkeypatch):
    import services.omb_runner as omb_runner

    runner, rec = fake_kubernetes
    seen = []

    async def capture(run_id, pool, namespace, **kwargs):
        rec.calls.append("capture")
        seen.append((run_id, pool.statefulset_name, pool.replicas))

    monkeypatch.setattr(omb_runner, "capture_run_zones", capture)
    run_id = await _run_row()

    await runner.start(run_id, "name: Kafka\n", "name: w\n", _pool("pool-ab12cd34", "omb-worker-pool-ab12cd34", 2))
    await asyncio.sleep(0)

    assert seen == [(run_id, "omb-worker-pool-ab12cd34", 2)]
    assert rec.calls.index("probe") < rec.calls.index("capture")
    assert "job" in rec.calls


@pytest.mark.asyncio
async def test_runner_does_not_wait_for_the_capture(db, fake_kubernetes, monkeypatch):
    import services.omb_runner as omb_runner

    runner, rec = fake_kubernetes
    never = asyncio.Event()

    async def hangs(*args, **kwargs):
        await never.wait()

    monkeypatch.setattr(omb_runner, "capture_run_zones", hangs)
    run_id = await _run_row()

    await asyncio.wait_for(runner.start(run_id, "name: Kafka\n", "name: w\n", _pool()), timeout=1.0)

    assert rec.calls[-1] == "job"
    never.set()


@pytest.mark.asyncio
async def test_runner_starts_the_job_when_the_capture_fails(db, fake_kubernetes, monkeypatch):
    import services.omb_runner as omb_runner

    runner, rec = fake_kubernetes

    async def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(omb_runner, "capture_run_zones", broken)
    run_id = await _run_row()

    await runner.start(run_id, "name: Kafka\n", "name: w\n", _pool())
    await asyncio.sleep(0)

    assert "job" in rec.calls


# --- the API ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_api_returns_both_lists(client, db):
    import database
    from models import Run

    async with database.AsyncSessionLocal() as session:
        session.add(Run(id=41, name="new", status="completed",
                        target_zones=json.dumps(["us-east-1a", "us-east-1b", "us-east-1c"]),
                        worker_zones=json.dumps(["us-east-1a"])))
        session.add(Run(id=40, name="old", status="completed"))
        await session.commit()

    one = (await client.get("/api/runs/41")).json()
    assert one["target_zones"] == ["us-east-1a", "us-east-1b", "us-east-1c"]
    assert one["worker_zones"] == ["us-east-1a"]

    listed = {r["id"]: r for r in (await client.get("/api/runs")).json()}
    assert listed[41]["target_zones"] == ["us-east-1a", "us-east-1b", "us-east-1c"]
    assert listed[41]["worker_zones"] == ["us-east-1a"]
    # A run from before this change: unknown on both sides.
    assert listed[40]["target_zones"] is None
    assert listed[40]["worker_zones"] is None

    timeline = {r["id"]: r for r in (await client.get("/api/runs/timeline")).json()}
    assert timeline[41]["worker_zones"] == ["us-east-1a"]
    assert timeline[40]["target_zones"] is None


@pytest.mark.asyncio
async def test_a_new_run_has_no_zones_until_it_starts(client, make_target):
    target = await make_target(zones=["us-east-1a"])

    resp = await client.post("/api/runs", json={
        "driver_content": "name: Kafka\n", "workload_content": "name: w\n",
        "pool_id": "default", "target_id": target["id"],
    })

    assert resp.status_code == 201, resp.text
    assert resp.json()["target_zones"] is None
    assert resp.json()["worker_zones"] is None


# --- database startup ---------------------------------------------------------


@pytest.mark.asyncio
async def test_database_whose_runs_table_has_no_zone_columns_still_starts():
    import database

    await database.engine.dispose()
    path = os.environ["OMB_DB_PATH"]
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE runs (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            name VARCHAR,
            status VARCHAR NOT NULL,
            started_at DATETIME,
            completed_at DATETIME
        );
        INSERT INTO runs (id, name, status) VALUES (5, 'before zones', 'completed');
    """)
    con.commit()
    con.close()

    await database.init_db()

    async with database.AsyncSessionLocal() as session:
        cols = {r[1] for r in await session.execute(text("PRAGMA table_info(runs)"))}
        assert {"target_zones", "worker_zones"} <= cols
        row = (await session.execute(text("SELECT name, target_zones, worker_zones FROM runs WHERE id = 5"))).one()
        assert tuple(row) == ("before zones", None, None)
    await database.engine.dispose()
