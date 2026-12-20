from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

from config import settings


class Base(DeclarativeBase):
    pass


engine = create_async_engine(
    f"sqlite+aiosqlite:///{settings.omb_db_path}",
    echo=False,
    connect_args={"check_same_thread": False},
)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_conn, _record):
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


async def init_db() -> None:
    import models  # noqa: F401 — registers ORM classes with Base.metadata
    from sqlalchemy import text
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Add worker metric columns to existing deployments where the table
        # already exists — SQLAlchemy create_all won't add new columns.
        for col_ddl in (
            "ALTER TABLE prometheus_samples ADD COLUMN worker_cpu_pct REAL",
            "ALTER TABLE prometheus_samples ADD COLUMN worker_memory_mib REAL",
            "ALTER TABLE prometheus_samples ADD COLUMN worker_throttle_pct REAL",
            "ALTER TABLE runs ADD COLUMN error_message TEXT",
            "ALTER TABLE prometheus_samples ADD COLUMN worker_memory_per_pod TEXT",
            "ALTER TABLE prometheus_samples ADD COLUMN worker_cpu_per_pod TEXT",
            "ALTER TABLE prometheus_samples ADD COLUMN worker_net_tx_per_pod TEXT",
            "ALTER TABLE prometheus_samples ADD COLUMN worker_net_drop_per_pod TEXT",
            "ALTER TABLE runs ADD COLUMN warmup_started_at DATETIME",
            "ALTER TABLE runs ADD COLUMN benchmark_started_at DATETIME",
            "ALTER TABLE runs ADD COLUMN worker_pool_id TEXT",
            "ALTER TABLE worker_pools ADD COLUMN warm_until DATETIME",
            "ALTER TABLE worker_pools ADD COLUMN name TEXT",
            "ALTER TABLE runs ADD COLUMN target_id INTEGER",
            "ALTER TABLE runs ADD COLUMN target_name TEXT",
            "ALTER TABLE sweeps ADD COLUMN target_id INTEGER",
            "ALTER TABLE sweeps ADD COLUMN target_name TEXT",
            "ALTER TABLE targets ADD COLUMN source TEXT",
            "ALTER TABLE runs ADD COLUMN launch_warning TEXT",
            "ALTER TABLE runs ADD COLUMN target_zones TEXT",
            "ALTER TABLE runs ADD COLUMN worker_zones TEXT",
        ):
            try:
                await conn.execute(text(col_ddl))
            except Exception:
                pass  # column already exists

        # Seed the default worker pool row (idempotent).
        # worker_pools table is created by create_all above; this row represents
        # the pre-existing omb-worker StatefulSet so existing runs are backward-compat.
        await conn.execute(text(
            "INSERT OR IGNORE INTO worker_pools (id, statefulset_name, service_name, replicas, status) "
            "VALUES ('default', 'omb-worker', 'omb-worker', 0, 'ready')"
        ))


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
