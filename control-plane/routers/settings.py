"""Settings router — GET/PUT /api/settings.

Holds install-wide benchmark behaviour only. Cluster connectivity and
Prometheus scrape config belong to targets (routers/targets.py).
"""
import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models import Setting
from schemas import BenchmarkBehaviorConfig, SettingsOut

logger = logging.getLogger(__name__)

router = APIRouter()

BENCHMARK_BEHAVIOR_KEY = "benchmark_behavior"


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


async def _settings_out(db: AsyncSession) -> SettingsOut:
    stored = await _load_setting(db, BENCHMARK_BEHAVIOR_KEY)
    return SettingsOut(benchmark_behavior=BenchmarkBehaviorConfig(**(stored or {})))


@router.get("", response_model=SettingsOut)
async def get_settings(db: AsyncSession = Depends(get_db)) -> SettingsOut:
    return await _settings_out(db)


@router.put("", response_model=SettingsOut)
async def update_settings(
    body: SettingsOut,
    db: AsyncSession = Depends(get_db),
) -> SettingsOut:
    try:
        if body.benchmark_behavior is not None:
            await _store_setting(db, BENCHMARK_BEHAVIOR_KEY, body.benchmark_behavior.model_dump())
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return await _settings_out(db)
