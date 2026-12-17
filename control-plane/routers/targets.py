"""
Targets router — the clusters that can be benchmarked.

GET/POST /api/targets, GET/PUT/DELETE /api/targets/{id},
GET /api/targets/scrape-health (is Prometheus scraping each target),
POST /api/targets/test-connection (unsaved form settings),
POST /api/targets/{id}/test-connection (saved settings).

A target holds how to connect to a cluster (ClusterConfig) and how to scrape
its metrics (PrometheusConfig). Every run and sweep records which target it
used. There is no global "the cluster" any more.
"""
import asyncio
import json
import logging
import re as _re
import time
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models import Run, Sweep, Target
from schemas import ClusterConfig, ConnectionTestIn, PrometheusConfig, RunStatus, TargetIn, TargetOut
from services import scrape_config, scrape_probe
from services.kafka_conn import kafka_client_kwargs
from services.scrape_config import ScrapeConfigError, inject_scrape_password
from services.scrape_health import (
    fetch_active_scrape_targets,
    fetch_last_reload_time,
    scrape_state,
    summarize_scrape_health,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _now() -> float:
    return time.time()

_CLUSTER_PASSWORD_FIELDS = ("sasl_password",)


# ---------------------------------------------------------------------------
# Password handling (moved unchanged from routers/settings.py)
# ---------------------------------------------------------------------------


def _merge_cluster(incoming: dict, stored: Optional[dict]) -> dict:
    """Preserve existing password fields when the incoming value is None."""
    out = dict(incoming)
    if stored is not None:
        for field in _CLUSTER_PASSWORD_FIELDS:
            if out.get(field) is None:
                out[field] = stored.get(field)
    return out


def _extract_scrape_password(scrape_yaml_str: str) -> tuple:
    """Extract basic_auth password from a scrape YAML string.

    Returns (redacted_yaml, plaintext_password).
    If no password found, returns (original_yaml, None).
    """
    pattern = r'(password:\s*)([^\n]+)'
    match = _re.search(pattern, scrape_yaml_str)
    if not match:
        return scrape_yaml_str, None
    plaintext = match.group(2).strip()
    redacted = _re.sub(pattern, r'\g<1>__REDACTED__', scrape_yaml_str, count=1)
    return redacted, plaintext


def _build_prometheus_out(stored: Optional[dict]) -> Optional[PrometheusConfig]:
    """Build a PrometheusConfig for the API response.

    BYOC: re-injects the stored password into the scrape YAML so the
    frontend can display the full (unredacted) YAML for editing.
    Self-hosted: normalises scrape_targets from the stored comma-separated string.
    """
    if stored is None:
        return None
    d = dict(stored)

    if d.get('mode') == 'byoc':
        raw_yaml = d.get('scrape_yaml') or ''
        password = d.get('scrape_yaml_password')
        if password and '__REDACTED__' in raw_yaml:
            d['scrape_yaml'] = inject_scrape_password(raw_yaml, password)
        d['scrape_targets'] = None
    else:
        scrape_str = d.pop('scrape_targets_str', None)
        if 'scrape_targets' not in d or d.get('scrape_targets') is None:
            if scrape_str:
                d['scrape_targets'] = [t.strip() for t in scrape_str.split(',') if t.strip()]
            else:
                d['scrape_targets'] = None
        d['scrape_yaml'] = None
        d['scrape_yaml_password'] = None

    return PrometheusConfig(**{k: v for k, v in d.items() if k in PrometheusConfig.model_fields})


def _prometheus_to_storage(config: PrometheusConfig, existing_stored: Optional[dict]) -> dict:
    """Convert a PrometheusConfig to the dict persisted in the DB.

    BYOC: stores scrape_yaml (redacted) + scrape_yaml_password (plaintext).
    Self-hosted: stores scrape_targets_str (comma-separated string).
    """
    d = config.model_dump()

    if config.mode == 'byoc':
        raw_yaml = d.get('scrape_yaml') or ''
        # If the client sent back a YAML that still contains __REDACTED__, the
        # password was not changed — preserve the existing value.
        if '__REDACTED__' in raw_yaml:
            d['scrape_yaml'] = raw_yaml
            d['scrape_yaml_password'] = (existing_stored or {}).get('scrape_yaml_password')
        else:
            redacted_yaml, plaintext = _extract_scrape_password(raw_yaml)
            d['scrape_yaml'] = redacted_yaml
            d['scrape_yaml_password'] = plaintext
        d.pop('scrape_targets', None)
        d['scrape_targets_str'] = ''
    else:
        targets: Optional[list] = d.pop('scrape_targets', None)
        d['scrape_targets_str'] = ','.join(targets) if targets else ''
        d['scrape_yaml'] = None
        d['scrape_yaml_password'] = None

    return d


# ---------------------------------------------------------------------------
# Row <-> API helpers
# ---------------------------------------------------------------------------


def target_cluster(target: Target) -> dict:
    """The stored ClusterConfig dict of a target."""
    return json.loads(target.cluster)


def target_prometheus(target: Target) -> Optional[dict]:
    """The stored Prometheus dict of a target, or None."""
    return json.loads(target.prometheus) if target.prometheus else None


def _target_out(target: Target) -> TargetOut:
    return TargetOut(
        id=target.id,
        name=target.name,
        zones=json.loads(target.zones) if target.zones else [],
        cluster=ClusterConfig(**target_cluster(target)),
        prometheus=_build_prometheus_out(target_prometheus(target)),
        created_at=target.created_at,
        updated_at=target.updated_at,
    )


def _clean_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not cleaned:
        raise HTTPException(status_code=422, detail="A target needs a name.")
    return cleaned


def _clean_zones(zones: Optional[list]) -> Optional[str]:
    cleaned = [z.strip() for z in (zones or []) if z and z.strip()]
    return json.dumps(cleaned) if cleaned else None


def _log_saved(target: Target, body: TargetIn) -> None:
    """Record what kind of scrape config a save carried, never its contents."""
    sent = body.prometheus
    if sent is None:
        kind = "none sent"
    elif sent.mode == "byoc":
        kind = f"scrape YAML ({len(sent.scrape_yaml or '')} chars)"
    else:
        kind = f"{len(sent.scrape_targets or [])} scrape target(s)"
    logger.info("Saved target %d %r: broker metrics %s", target.id, target.name, kind)


async def _name_taken(db: AsyncSession, name: str, except_id: Optional[int]) -> bool:
    stmt = select(Target.id).where(Target.name == name)
    if except_id is not None:
        stmt = stmt.where(Target.id != except_id)
    return (await db.execute(stmt)).first() is not None


async def _check_scrape_config(db: AsyncSession, target_id: Optional[int], stored: Optional[dict]) -> None:
    """Reject scrape YAML that is unusable or reuses another target's job name."""
    try:
        hit = scrape_config.find_job_name_collision(
            target_id, stored, await scrape_config.load_scrape_targets(db)
        )
    except ScrapeConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if hit:
        job_name, other = hit
        raise HTTPException(
            status_code=422,
            detail=(
                f'Scrape job name "{job_name}" is already used by target "{other}". '
                "Job names must be unique across targets."
            ),
        )


async def get_target_or_404(db: AsyncSession, target_id: int) -> Target:
    target = await db.get(Target, target_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Target not found")
    return target


async def resolve_target_for_new_run(db: AsyncSession, target_id: Optional[int]) -> Target:
    """The target a new run or sweep will use.

    A given target_id must exist. With none given, the only target is used;
    with no targets or several there is nothing safe to assume, so 422.
    """
    if target_id is not None:
        target = await db.get(Target, target_id)
        if target is None:
            raise HTTPException(status_code=422, detail=f"Target {target_id} does not exist.")
        return target

    targets = (await db.execute(select(Target).limit(2))).scalars().all()
    if not targets:
        raise HTTPException(status_code=422, detail="No targets exist yet. Add a target first.")
    if len(targets) > 1:
        raise HTTPException(
            status_code=422,
            detail="target_id is required when more than one target exists.",
        )
    return targets[0]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("", response_model=list[TargetOut])
async def list_targets(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Target).order_by(Target.name))).scalars().all()
    return [_target_out(t) for t in rows]


@router.post("", response_model=TargetOut, status_code=201)
async def create_target(body: TargetIn, db: AsyncSession = Depends(get_db)):
    name = _clean_name(body.name)
    if await _name_taken(db, name, None):
        raise HTTPException(status_code=409, detail=f'A target named "{name}" already exists.')

    prometheus = _prometheus_to_storage(body.prometheus, None) if body.prometheus else None
    await _check_scrape_config(db, None, prometheus)

    target = Target(
        name=name,
        zones=_clean_zones(body.zones),
        cluster=json.dumps(body.cluster.model_dump()),
        prometheus=json.dumps(prometheus) if prometheus else None,
    )
    db.add(target)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail=f'A target named "{name}" already exists.')
    await db.refresh(target)

    await scrape_config.sync_scrape_secret_from_db(db)
    _log_saved(target, body)
    return _target_out(target)


# Declared before /{target_id} so "scrape-health" is not read as an id.
@router.get("/scrape-health")
async def scrape_health(db: AsyncSession = Depends(get_db)) -> dict:
    """Whether Prometheus is really scraping each target.

    ``{"available": bool, "targets": {"<id>": {"state", "up", "down", "error"}}}``.
    state is none (no scrape config), pending (saved or changed, and Prometheus
    has not scraped with it yet), up,
    partial, down, or unknown when Prometheus could not be asked.
    """
    active = await fetch_active_scrape_targets()
    by_name = summarize_scrape_health(active) if active is not None else {}
    reloaded_at = await fetch_last_reload_time() if active is not None else None
    now = _now()
    out = {}
    for target in await scrape_config.load_scrape_targets(db):
        try:
            has_config = bool(scrape_config.scrape_job_names(target["id"], target["prometheus"]))
        except ScrapeConfigError:
            has_config = True
        health = by_name.get(target["name"])
        if active is None and has_config:
            state = "unknown"
        else:
            state = scrape_state(
                has_config, health,
                changed_at=scrape_config.scrape_config_changed_at(target["id"]),
                reloaded_at=reloaded_at, now=now,
            )
        out[str(target["id"])] = {
            "state": state,
            "up": health["up"] if health else 0,
            "down": health["down"] if health else 0,
            "error": health["error"] if health else None,
        }
    return {"available": active is not None, "targets": out}


@router.get("/{target_id}", response_model=TargetOut)
async def get_target(target_id: int, db: AsyncSession = Depends(get_db)):
    return _target_out(await get_target_or_404(db, target_id))


@router.put("/{target_id}", response_model=TargetOut)
async def update_target(target_id: int, body: TargetIn, db: AsyncSession = Depends(get_db)):
    """Replace a target.

    Password fields: a None sasl_password keeps the stored one, and scrape
    YAML sent back still containing __REDACTED__ keeps its stored password.
    A null prometheus removes the target's scrape config.
    """
    target = await get_target_or_404(db, target_id)
    name = _clean_name(body.name)
    if await _name_taken(db, name, target_id):
        raise HTTPException(status_code=409, detail=f'A target named "{name}" already exists.')

    cluster = _merge_cluster(body.cluster.model_dump(), target_cluster(target))
    prometheus = (
        _prometheus_to_storage(body.prometheus, target_prometheus(target)) if body.prometheus else None
    )
    await _check_scrape_config(db, target_id, prometheus)

    target.name = name
    target.zones = _clean_zones(body.zones)
    target.cluster = json.dumps(cluster)
    target.prometheus = json.dumps(prometheus) if prometheus else None
    target.updated_at = datetime.utcnow()
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail=f'A target named "{name}" already exists.')
    await db.refresh(target)

    # The omb_target label carries the name, so a rename also needs a rebuild.
    await scrape_config.sync_scrape_secret_from_db(db)
    _log_saved(target, body)
    return _target_out(target)


@router.delete("/{target_id}", status_code=204)
async def delete_target(target_id: int, db: AsyncSession = Depends(get_db)):
    """Delete a target. Refused while a run or sweep is still using it.

    Finished runs keep their target_name snapshot, so history is unaffected.
    """
    target = await get_target_or_404(db, target_id)

    active_run = (await db.execute(
        select(Run.id).where(
            Run.target_id == target_id,
            Run.status.in_([RunStatus.pending.value, RunStatus.running.value]),
        ).limit(1)
    )).first()
    # Between a sweep's runs nothing is pending or running, but more are coming.
    active_sweep = (await db.execute(
        select(Sweep.id).where(Sweep.target_id == target_id, Sweep.status == "running").limit(1)
    )).first()
    if active_run or active_sweep:
        what = f"run {active_run[0]}" if active_run else f"sweep {active_sweep[0]}"
        raise HTTPException(
            status_code=409,
            detail=f'Target "{target.name}" is in use by {what}. Wait for it to finish or cancel it first.',
        )

    await db.delete(target)
    await db.commit()
    await scrape_config.sync_scrape_secret_from_db(db)


def _new_producer(**kwargs):
    """Build the aiokafka producer used by test-connection. Separate so tests can replace it."""
    from aiokafka import AIOKafkaProducer  # noqa: PLC0415

    return AIOKafkaProducer(**kwargs)


@router.post("/test-connection")
async def test_unsaved_connection(body: ConnectionTestIn, db: AsyncSession = Depends(get_db)) -> dict:
    """Test the cluster settings in the request, without saving anything.

    This is the Test button on the target form. When editing, the form leaves
    the password out unless it was changed, so ``target_id`` says whose saved
    password to use.
    """
    stored = None
    if body.target_id is not None:
        stored = target_cluster(await get_target_or_404(db, body.target_id))
    return await _probe_cluster(_merge_cluster(body.cluster.model_dump(), stored))


@router.post("/{target_id}/test-connection")
async def test_connection(target_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    """Test this target's saved settings: its brokers, and its metrics endpoint.

    The Kafka result is ``success`` / ``message`` as before. ``metrics`` is
    ``{"success": True | False | None, "message"}`` from fetching the scrape
    endpoints directly; None means no scrape config.
    """
    target = await get_target_or_404(db, target_id)
    result = await _probe_cluster(target_cluster(target))
    result["metrics"] = await scrape_probe.probe_scrape(target.id, target_prometheus(target))
    return result


async def _probe_cluster(cluster: dict) -> dict:
    """Start and immediately stop a producer with these cluster settings.

    Returns ``{"success": bool, "message": str}``.
    """
    producer_kwargs = kafka_client_kwargs(cluster)
    if producer_kwargs is None:
        return {"success": False, "message": "bootstrap_servers is not configured."}
    bootstrap = producer_kwargs["bootstrap_servers"]

    try:
        from aiokafka.errors import KafkaConnectionError  # noqa: PLC0415
        producer = _new_producer(**producer_kwargs)
    except ImportError:
        raise HTTPException(
            status_code=500,
            detail="aiokafka is not installed — cannot test broker connectivity.",
        )

    try:
        await asyncio.wait_for(producer.start(), timeout=10.0)
        await producer.stop()
        return {
            "success": True,
            "message": f"Successfully connected to broker at {bootstrap}.",
        }
    except asyncio.TimeoutError:
        logger.warning("test-connection timed out for %s", bootstrap)
        return {
            "success": False,
            "message": (
                f"Connection to {bootstrap} timed out after 10 s. "
                "Check the broker address and that it is reachable from this cluster."
            ),
        }
    except KafkaConnectionError:
        logger.warning("test-connection KafkaConnectionError for %s", bootstrap)
        return {
            "success": False,
            "message": (
                f"Could not connect to broker at {bootstrap} "
                f"(tried with TLS {'on' if cluster.get('tls_enabled') else 'off'}, "
                f"SASL {'on' if cluster.get('sasl_enabled') else 'off'}). "
                "Check the address and network path, and that TLS and SASL match "
                "what the cluster requires: a broker that requires them closes "
                "the connection. Redpanda Cloud requires both."
            ),
        }
    except Exception:
        logger.exception("test-connection unexpected error for %s", bootstrap)
        return {
            "success": False,
            "message": (
                f"Failed to connect to {bootstrap}. "
                "Check broker address, TLS settings, and SASL credentials."
            ),
        }
    finally:
        try:
            await producer.stop()
        except Exception:
            pass
