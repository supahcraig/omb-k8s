"""
Where a run's workers were, and where its cluster was: two labels per run.

Captured once the run's workers have answered the readiness probe, so the pool
is claimed and its pods are running. Both are snapshots, stored as JSON lists
on the run; None means unknown. Capturing is best effort: it is bounded by
CAPTURE_SECONDS, never raises, and the runner does not wait for it, so it can
never fail or delay a run. Nothing here changes where workers run.
"""
import asyncio
import json
import logging
from typing import Optional

from sqlalchemy import update

from database import AsyncSessionLocal
from models import Run, Target, WorkerPool
from services.k8s_client import load_incluster_once, run_sync
from services.node_zones import fetch_node_zones

logger = logging.getLogger(__name__)

# Reading pods and nodes is given at most this long.
CAPTURE_SECONDS = 5.0

# Running captures, so a task is not dropped before it finishes.
_tasks: set = set()


async def worker_zones(core_api, pool: WorkerPool, namespace: str) -> Optional[list]:
    """The distinct zones of the pool's worker pods, sorted; None if any is unknown.

    A pool's pods are {statefulset_name}-0 .. -{replicas-1}, for the default
    pool and named pools alike. A partial answer is not given: with one worker's
    zone missing, "all in one zone" could be claimed wrongly.
    """
    names = [f"{pool.statefulset_name}-{i}" for i in range(pool.replicas or 0)]
    if not names:
        return None
    try:
        pod_list = await run_sync(core_api.list_namespaced_pod, namespace, _request_timeout=(5.0, 15.0))
    except Exception as exc:
        logger.warning("Could not list pods, worker zones will be unknown: %s", exc)
        return None
    node_of = {pod.metadata.name: pod.spec.node_name for pod in pod_list.items}
    zone_of_node = await fetch_node_zones(core_api)
    zones = set()
    for name in names:
        zone = zone_of_node.get(node_of.get(name) or "")
        if not zone:
            return None
        zones.add(zone)
    return sorted(zones)


async def _target_zones(run_id: int) -> Optional[list]:
    """The zones the run's own target has now (after the refresh at launch); None if it has none."""
    async with AsyncSessionLocal() as db:
        run = await db.get(Run, run_id)
        if run is None or run.target_id is None:
            return None
        target = await db.get(Target, run.target_id)
        if target is None or not target.zones:
            return None
        zones = json.loads(target.zones)
        return list(zones) or None


async def _store(run_id: int, target_zones: Optional[list], workers: Optional[list]) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(update(Run).where(Run.id == run_id).values(
            target_zones=json.dumps(target_zones) if target_zones else None,
            worker_zones=json.dumps(workers) if workers else None,
        ))
        await db.commit()


async def capture_run_zones(run_id: int, pool: WorkerPool, namespace: str, core_api=None) -> None:
    """Record the run's target zones and worker zones. Never raises."""
    try:
        target_zones = await _target_zones(run_id)
    except Exception as exc:
        logger.warning("Run %d: could not read its target's zones: %s", run_id, exc)
        target_zones = None
    workers = None
    try:
        if core_api is None:
            from kubernetes import client as k8s_client

            load_incluster_once()
            core_api = k8s_client.CoreV1Api()
        workers = await asyncio.wait_for(worker_zones(core_api, pool, namespace), CAPTURE_SECONDS)
    except Exception as exc:     # including the timeout
        logger.warning("Run %d: worker zones are unknown: %r", run_id, exc)
    try:
        await _store(run_id, target_zones, workers)
        logger.info("Run %d zones: target %s, workers %s", run_id, target_zones or "unknown", workers or "unknown")
    except Exception as exc:
        logger.warning("Run %d: could not store its zones: %s", run_id, exc)


def start_capture(run_id: int, pool: WorkerPool, namespace: str, capture=None) -> None:
    """Capture in the background: the run goes on without waiting for it."""
    capture = capture or capture_run_zones

    async def _guarded():
        try:
            await capture(run_id, pool, namespace)
        except Exception as exc:
            logger.warning("Run %d: zone capture failed: %s", run_id, exc)

    task = asyncio.create_task(_guarded())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
