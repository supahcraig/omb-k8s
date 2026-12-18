"""Settings router — GET/PUT /api/settings.

Holds install-wide settings: benchmark behaviour, and the link to the Redpanda
cluster manager (this install's network, the cluster manager's address, and a
connection test). Cluster connectivity and Prometheus scrape config belong to
targets (routers/targets.py).
"""
import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models import Setting
from schemas import (
    BenchmarkBehaviorConfig,
    ClusterManagerTestIn,
    ClusterManagerTestOut,
    NetworkOut,
    SettingsOut,
)
from services import cluster_manager

logger = logging.getLogger(__name__)

router = APIRouter()

BENCHMARK_BEHAVIOR_KEY = "benchmark_behavior"
CLUSTER_MANAGER_KEY = "cluster_manager"


async def _load_setting(db: AsyncSession, key: str) -> Optional[dict]:
    """Load a setting from the DB and parse the JSON value.  Returns None if
    the key does not exist."""
    row: Optional[Setting] = await db.get(Setting, key)
    if row is None:
        return None
    return json.loads(row.value)


async def _store_setting(db: AsyncSession, key: str, data: dict) -> None:
    """Stage a setting upsert. Caller is responsible for commit/rollback."""
    setting = Setting(key=key, value=json.dumps(data))
    await db.merge(setting)


async def load_cluster_manager_address(db: AsyncSession) -> str:
    """The saved cluster manager address, or "" when none is set."""
    stored = await _load_setting(db, CLUSTER_MANAGER_KEY)
    return (stored or {}).get("address") or ""


async def _settings_out(db: AsyncSession) -> SettingsOut:
    stored = await _load_setting(db, BENCHMARK_BEHAVIOR_KEY)
    return SettingsOut(
        benchmark_behavior=BenchmarkBehaviorConfig(**(stored or {})),
        cluster_manager_address=await load_cluster_manager_address(db),
    )


@router.get("", response_model=SettingsOut)
async def get_settings(db: AsyncSession = Depends(get_db)) -> SettingsOut:
    return await _settings_out(db)


@router.put("", response_model=SettingsOut)
async def update_settings(
    body: SettingsOut,
    db: AsyncSession = Depends(get_db),
) -> SettingsOut:
    address = None
    if body.cluster_manager_address is not None:
        try:
            address = cluster_manager.tidy_address(body.cluster_manager_address)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"Cluster manager address: {exc}")
    try:
        if address is not None:
            await _store_setting(db, CLUSTER_MANAGER_KEY, {"address": address})
        if body.benchmark_behavior is not None:
            await _store_setting(db, BENCHMARK_BEHAVIOR_KEY, body.benchmark_behavior.model_dump())
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return await _settings_out(db)


@router.get("/network", response_model=NetworkOut)
async def get_network() -> NetworkOut:
    """This install's cloud, region, VPC and the ranges its control-plane pods call from."""
    return NetworkOut(**cluster_manager.our_network())


@router.post("/cluster-manager/test", response_model=ClusterManagerTestOut)
async def test_cluster_manager(
    body: ClusterManagerTestIn,
    db: AsyncSession = Depends(get_db),
) -> ClusterManagerTestOut:
    """Check the cluster manager answers at the typed address, or the saved one if none is typed."""
    address = body.address if body.address is not None else await load_cluster_manager_address(db)
    return ClusterManagerTestOut(**await cluster_manager.check_link(address))
