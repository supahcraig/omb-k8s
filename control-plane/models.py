from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from database import Base


class Run(Base):
    __tablename__ = "runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=True)
    status = Column(String, nullable=False, default="pending")
    # "pending" | "running" | "completed" | "failed" | "cancelled"
    started_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    warmup_started_at = Column(DateTime, nullable=True)
    benchmark_started_at = Column(DateTime, nullable=True)
    # Full YAML snapshots stored as raw text (not JSON) for immutability
    driver_config = Column(Text, nullable=True)
    workload_config = Column(Text, nullable=True)
    sweep_id = Column(Integer, nullable=True)  # not FK-constrained intentionally
    sweep_params = Column(Text, nullable=True)  # stored as JSON text
    error_message = Column(Text, nullable=True)
    worker_pool_id = Column(String, nullable=True)  # FK to worker_pools.id; null = default pool
    # The cluster this run benchmarks. target_name is a snapshot taken at
    # creation so history reads correctly after a rename or delete; target_id
    # is not FK-constrained for the same reason. Both null on runs that
    # predate targets.
    target_id = Column(Integer, nullable=True)
    target_name = Column(String, nullable=True)
    # Why the target could not be refreshed from the cluster manager when this
    # run started; the run then used the target's stored addresses.
    launch_warning = Column(Text, nullable=True)
    # Where the run's cluster and workers were when it started using its
    # workers: JSON lists of zones, captured by services/run_zones.py. Null is
    # unknown (nodes could not be read, the target has no zones, or the run
    # predates these columns). Labels only.
    target_zones = Column(Text, nullable=True)
    worker_zones = Column(Text, nullable=True)

    metrics = relationship(
        "Metrics",
        back_populates="run",
        uselist=False,
        cascade="all, delete-orphan",
    )
    prometheus_samples = relationship(
        "PrometheusSample",
        back_populates="run",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Metrics(Base):
    __tablename__ = "metrics"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(
        Integer,
        ForeignKey("runs.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )

    publish_rate_avg = Column(Float, nullable=True)

    publish_latency_avg = Column(Float, nullable=True)
    publish_latency_p50 = Column(Float, nullable=True)
    publish_latency_p75 = Column(Float, nullable=True)
    publish_latency_p95 = Column(Float, nullable=True)
    publish_latency_p99 = Column(Float, nullable=True)
    publish_latency_p999 = Column(Float, nullable=True)
    publish_latency_p9999 = Column(Float, nullable=True)
    publish_latency_max = Column(Float, nullable=True)

    end_to_end_latency_avg = Column(Float, nullable=True)
    end_to_end_latency_p50 = Column(Float, nullable=True)
    end_to_end_latency_p75 = Column(Float, nullable=True)
    end_to_end_latency_p95 = Column(Float, nullable=True)
    end_to_end_latency_p99 = Column(Float, nullable=True)
    end_to_end_latency_p999 = Column(Float, nullable=True)
    end_to_end_latency_p9999 = Column(Float, nullable=True)
    end_to_end_latency_max = Column(Float, nullable=True)

    consume_rate_avg = Column(Float, nullable=True)
    backlog_avg = Column(Float, nullable=True)
    backlog_timeseries = Column(Text, nullable=True)       # JSON text
    throughput_timeseries = Column(Text, nullable=True)    # JSON text

    run = relationship("Run", back_populates="metrics")


class PrometheusSample(Base):
    __tablename__ = "prometheus_samples"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(
        Integer,
        ForeignKey("runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    t = Column(Integer, nullable=False)  # elapsed seconds
    bytes_in_per_sec = Column(Float, nullable=True)
    bytes_out_per_sec = Column(Float, nullable=True)
    records_per_sec = Column(Float, nullable=True)
    worker_cpu_pct = Column(Float, nullable=True)      # avg % of 4-core limit across workers
    worker_memory_mib = Column(Float, nullable=True)   # avg memory working set in MiB
    worker_throttle_pct = Column(Float, nullable=True) # max throttled-periods % across workers
    worker_memory_per_pod = Column(Text, nullable=True)  # JSON: {"omb-worker-0": MiB, ...}
    worker_cpu_per_pod = Column(Text, nullable=True)     # JSON: {"omb-worker-0": pct, ...}
    worker_net_tx_per_pod = Column(Text, nullable=True)  # JSON: {"omb-worker-0": bytes_per_sec, ...}
    worker_net_drop_per_pod = Column(Text, nullable=True)  # JSON: {"omb-worker-0": drops_per_sec, ...}

    run = relationship("Run", back_populates="prometheus_samples")


class Sweep(Base):
    __tablename__ = "sweeps"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False)
    status = Column(String, nullable=False, default="running")
    # "running" | "completed" | "cancelled"
    parameter_axes = Column(Text, nullable=True)   # JSON text
    cooldown_seconds = Column(Integer, nullable=False, default=60)
    started_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    # Same snapshot rule as Run.target_id / Run.target_name.
    target_id = Column(Integer, nullable=True)
    target_name = Column(String, nullable=True)


class Target(Base):
    """A cluster that can be benchmarked: how to connect to it and how to scrape it."""

    __tablename__ = "targets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False, unique=True)
    # ClusterConfig as JSON, including sasl_password in plaintext (see CLAUDE.md).
    cluster = Column(Text, nullable=False)
    # Stored Prometheus config as JSON, or null. BYOC keeps the scrape YAML
    # redacted with its password in a separate key; see routers/targets.py.
    prometheus = Column(Text, nullable=True)
    # JSON list of free-text zone names. Stored and displayed only.
    zones = Column(Text, nullable=True)
    # Where an imported target came from, as JSON (kind, cluster_id,
    # cluster_name, refreshed_at), or null for a target made by hand.
    source = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Workload(Base):
    __tablename__ = "workloads"

    id = Column(String, primary_key=True, default=lambda: str(uuid4()))
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    content = Column(Text, nullable=False)        # full YAML content
    is_bundled = Column(Boolean, default=False)
    cloned_from_id = Column(String, nullable=True)  # no FK — source may be deleted
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_used_at = Column(DateTime, nullable=True)
    # Intentionally no FK constraint — runs.id is INTEGER but kept as String
    # to avoid cross-type FK complications and for flexibility.
    last_used_run_id = Column(String, nullable=True)


class Driver(Base):
    __tablename__ = "drivers"

    id = Column(String, primary_key=True, default=lambda: str(uuid4()))
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    content = Column(Text, nullable=False)
    is_bundled = Column(Boolean, default=False)
    cloned_from_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class WorkerPool(Base):
    __tablename__ = "worker_pools"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=True)           # SE-provided display name
    statefulset_name = Column(String, nullable=False)
    service_name = Column(String, nullable=False)
    replicas = Column(Integer, nullable=False, default=0)
    status = Column(String, nullable=False, default="ready")
    # "provisioning" | "ready" | "in_use" | "tearing_down" | "deleted"
    claimed_by_run_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    released_at = Column(DateTime, nullable=True)


class Setting(Base):
    __tablename__ = "settings"

    key = Column(String, primary_key=True)
    value = Column(Text, nullable=False)


class RunResult(Base):
    __tablename__ = "run_results"

    run_id = Column(
        Integer,
        ForeignKey("runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    publish_p50    = Column(Float, nullable=True)
    publish_p75    = Column(Float, nullable=True)
    publish_p95    = Column(Float, nullable=True)
    publish_p99    = Column(Float, nullable=True)
    publish_p999   = Column(Float, nullable=True)
    publish_p9999  = Column(Float, nullable=True)
    publish_max    = Column(Float, nullable=True)
    publish_avg    = Column(Float, nullable=True)
    e2e_p50        = Column(Float, nullable=True)
    e2e_p75        = Column(Float, nullable=True)
    e2e_p95        = Column(Float, nullable=True)
    e2e_p99        = Column(Float, nullable=True)
    e2e_p999       = Column(Float, nullable=True)
    e2e_p9999      = Column(Float, nullable=True)
    e2e_max        = Column(Float, nullable=True)
    e2e_avg        = Column(Float, nullable=True)
    publish_quantiles_json = Column(Text, nullable=True)
    e2e_quantiles_json     = Column(Text, nullable=True)
    parsed_at = Column(DateTime, default=datetime.utcnow)
