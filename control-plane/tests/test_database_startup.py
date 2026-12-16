"""The database must come up on a fresh install and on one created before targets existed."""
import os
import sqlite3

import pytest
from sqlalchemy import text

# The runs, sweeps and settings tables exactly as they were before targets.
_OLD_SCHEMA = """
CREATE TABLE runs (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    name VARCHAR,
    status VARCHAR NOT NULL,
    started_at DATETIME,
    completed_at DATETIME,
    warmup_started_at DATETIME,
    benchmark_started_at DATETIME,
    driver_config TEXT,
    workload_config TEXT,
    sweep_id INTEGER,
    sweep_params TEXT,
    error_message TEXT,
    worker_pool_id VARCHAR
);
CREATE TABLE sweeps (
    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
    name VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    parameter_axes TEXT,
    cooldown_seconds INTEGER NOT NULL,
    started_at DATETIME,
    completed_at DATETIME
);
CREATE TABLE settings (
    "key" VARCHAR NOT NULL PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT INTO runs (id, name, status) VALUES (7, 'old run', 'completed');
INSERT INTO sweeps (id, name, status, cooldown_seconds) VALUES (3, 'old sweep', 'completed', 60);
INSERT INTO settings ("key", value) VALUES ('cluster', '{"mode": "self-hosted", "bootstrap_servers": "old:9092"}');
INSERT INTO settings ("key", value) VALUES ('prometheus', '{"mode": "self-hosted", "scrape_targets_str": "old:9644"}');
"""


async def _columns(session, table):
    rows = await session.execute(text(f"PRAGMA table_info({table})"))
    return {r[1] for r in rows}


@pytest.mark.asyncio
async def test_fresh_database_has_no_targets(db):
    count = (await db.execute(text("SELECT COUNT(*) FROM targets"))).scalar()

    assert count == 0
    assert {"target_id", "target_name"} <= await _columns(db, "runs")
    assert {"target_id", "target_name"} <= await _columns(db, "sweeps")


@pytest.mark.asyncio
async def test_database_from_before_targets_still_starts():
    import database

    await database.engine.dispose()
    path = os.environ["OMB_DB_PATH"]
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.executescript(_OLD_SCHEMA)
    con.commit()
    con.close()

    await database.init_db()

    async with database.AsyncSessionLocal() as session:
        assert {"target_id", "target_name"} <= await _columns(session, "runs")
        assert {"target_id", "target_name"} <= await _columns(session, "sweeps")
        # No migration: the old cluster setting is not turned into a target,
        # and old rows are left without one.
        assert (await session.execute(text("SELECT COUNT(*) FROM targets"))).scalar() == 0
        old_run = (await session.execute(text("SELECT name, target_id, target_name FROM runs WHERE id = 7"))).one()
        assert tuple(old_run) == ("old run", None, None)
    await database.engine.dispose()


@pytest.mark.asyncio
async def test_starting_twice_is_harmless(db):
    import database

    await database.init_db()

    assert (await db.execute(text("SELECT COUNT(*) FROM targets"))).scalar() == 0
