from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional  # noqa: F401 — Any kept for SweepCreate.parameter_axes

from pydantic import BaseModel, field_validator


def zone_list(value):
    """A run's stored zones (JSON text, or null for unknown) as a list or None."""
    if value is None or isinstance(value, list):
        return value
    import json
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, list) and parsed else None


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class RunStatus(str, Enum):
    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


class MetricsOut(BaseModel):
    id: int
    run_id: int

    publish_rate_avg: Optional[float] = None

    publish_latency_avg: Optional[float] = None
    publish_latency_p50: Optional[float] = None
    publish_latency_p75: Optional[float] = None
    publish_latency_p95: Optional[float] = None
    publish_latency_p99: Optional[float] = None
    publish_latency_p999: Optional[float] = None
    publish_latency_p9999: Optional[float] = None
    publish_latency_max: Optional[float] = None

    end_to_end_latency_avg: Optional[float] = None
    end_to_end_latency_p50: Optional[float] = None
    end_to_end_latency_p75: Optional[float] = None
    end_to_end_latency_p95: Optional[float] = None
    end_to_end_latency_p99: Optional[float] = None
    end_to_end_latency_p999: Optional[float] = None
    end_to_end_latency_p9999: Optional[float] = None
    end_to_end_latency_max: Optional[float] = None

    consume_rate_avg: Optional[float] = None
    backlog_avg: Optional[float] = None
    backlog_timeseries: Optional[str] = None    # JSON text
    throughput_timeseries: Optional[str] = None  # JSON text

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


class RunListItem(BaseModel):
    id: int
    name: Optional[str] = None
    status: RunStatus
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    sweep_id: Optional[int] = None
    sweep_name: Optional[str] = None
    target_id: Optional[int] = None
    target_name: Optional[str] = None  # snapshot from creation; None on runs that predate targets
    target_zones: Optional[List[str]] = None  # see RunOut
    worker_zones: Optional[List[str]] = None
    # Key summary metric fields for table display
    publish_rate_avg: Optional[float] = None
    publish_latency_avg: Optional[float] = None
    publish_latency_p99: Optional[float] = None
    publish_latency_p999: Optional[float] = None
    end_to_end_latency_avg: Optional[float] = None
    end_to_end_latency_p99: Optional[float] = None
    end_to_end_latency_p999: Optional[float] = None
    consume_rate_avg: Optional[float] = None

    model_config = {"from_attributes": True}

    @field_validator("target_zones", "worker_zones", mode="before")
    @classmethod
    def _zones(cls, value):
        return zone_list(value)


class RunOut(BaseModel):
    id: int
    name: Optional[str] = None
    status: RunStatus
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    warmup_started_at: Optional[datetime] = None
    benchmark_started_at: Optional[datetime] = None
    driver_config: Optional[str] = None
    workload_config: Optional[str] = None
    sweep_id: Optional[int] = None
    sweep_params: Optional[str] = None
    error_message: Optional[str] = None
    target_id: Optional[int] = None
    target_name: Optional[str] = None  # snapshot from creation; None on runs that predate targets
    launch_warning: Optional[str] = None  # the refresh from the cluster manager at launch did not happen
    # Where the target and the workers were when the run started; None is unknown.
    target_zones: Optional[List[str]] = None
    worker_zones: Optional[List[str]] = None
    metrics: Optional[MetricsOut] = None

    model_config = {"from_attributes": True}

    @field_validator("target_zones", "worker_zones", mode="before")
    @classmethod
    def _zones(cls, value):
        return zone_list(value)


# ---------------------------------------------------------------------------
# Sweeps
# ---------------------------------------------------------------------------


class SweepCreate(BaseModel):
    name: Optional[str] = None
    workload_parameter_axes: Dict[str, Any] = {}
    driver_parameter_axes: Dict[str, Any] = {}
    parameter_axes: Optional[Dict[str, Any]] = None  # deprecated: treated as workload_parameter_axes
    cooldown_seconds: int = 60
    workload_content: str
    driver_base_content: str
    pool_id: str
    target_id: Optional[int] = None  # may be omitted only when exactly one target exists

    @property
    def effective_workload_axes(self) -> Dict[str, Any]:
        """Return workload axes, falling back to deprecated parameter_axes."""
        if self.workload_parameter_axes:
            return self.workload_parameter_axes
        return self.parameter_axes or {}


class SweepOut(BaseModel):
    id: int
    name: Optional[str] = None
    status: str
    parameter_axes: Optional[str] = None   # JSON text from DB
    cooldown_seconds: int
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    target_id: Optional[int] = None
    target_name: Optional[str] = None
    best_publish_p99: Optional[float] = None
    best_publish_p999: Optional[float] = None
    best_e2e_p99: Optional[float] = None
    best_e2e_p999: Optional[float] = None

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Workloads
# ---------------------------------------------------------------------------


class WorkloadOut(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    content: str
    is_bundled: bool
    cloned_from_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    last_used_run_id: Optional[str] = None

    model_config = {"from_attributes": True}


class WorkloadCreate(BaseModel):
    name: str
    description: Optional[str] = None
    content: str
    cloned_from_id: Optional[str] = None


class WorkloadUpdate(BaseModel):
    name: str
    description: Optional[str] = None
    content: str


# ---------------------------------------------------------------------------
# Drivers
# ---------------------------------------------------------------------------


class DriverOut(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    content: str
    is_bundled: bool
    cloned_from_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class DriverCreate(BaseModel):
    name: str
    description: Optional[str] = None
    content: str
    cloned_from_id: Optional[str] = None


class DriverUpdate(BaseModel):
    name: str
    description: Optional[str] = None
    content: str


# ---------------------------------------------------------------------------
# Targets — the clusters being benchmarked
# ---------------------------------------------------------------------------


class ClusterConfig(BaseModel):
    mode: str  # "byoc" | "self-hosted"
    bootstrap_servers: str
    tls_enabled: bool = False
    tls_skip_verify: bool = False
    tls_ca_cert: Optional[str] = None
    sasl_enabled: bool = False
    sasl_mechanism: Optional[str] = None   # SCRAM-SHA-256 | SCRAM-SHA-512 | PLAIN
    sasl_username: Optional[str] = None
    sasl_password: Optional[str] = None    # returned on read: DriverForm embeds it (see CLAUDE.md)


class PrometheusConfig(BaseModel):
    mode: str  # "byoc" | "self-hosted"
    scrape_yaml: Optional[str] = None           # BYOC: full scrape job YAML (password stored as __REDACTED__)
    scrape_yaml_password: Optional[str] = None  # BYOC: encrypted password extracted from scrape_yaml
    scrape_targets: Optional[List[str]] = None  # self-hosted, comma-separated


class TargetSource(BaseModel):
    """Where an imported target came from. Refresh fetches it from here again."""
    kind: str  # "cluster-manager"
    cluster_id: str
    cluster_name: str
    refreshed_at: Optional[datetime] = None


class TargetIn(BaseModel):
    name: str
    zones: Optional[List[str]] = None  # free text; stored and displayed only
    cluster: ClusterConfig
    prometheus: Optional[PrometheusConfig] = None
    source: Optional[TargetSource] = None  # omitted on update: the stored source is kept


class ConnectionTestIn(BaseModel):
    """Cluster settings to test before they are saved."""
    cluster: ClusterConfig
    target_id: Optional[int] = None  # when editing: whose saved password to fall back on


class TargetOut(BaseModel):
    id: int
    name: str
    zones: List[str] = []
    cluster: ClusterConfig
    prometheus: Optional[PrometheusConfig] = None
    source: Optional[TargetSource] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ImportedAs(BaseModel):
    id: int
    name: str


class ImportableCluster(BaseModel):
    """One of the cluster manager's clusters, as the import list shows it."""
    id: str
    name: str
    state: str
    running: bool
    zones: list[str] = []          # one, three, or none while it holds no machines
    imported_as: Optional[ImportedAs] = None  # the target already made from it


class TargetChange(BaseModel):
    field: str  # bootstrap_servers | scrape_targets | zones
    before: Any = None
    after: Any = None


class TargetRefreshOut(BaseModel):
    refreshed: bool
    message: str
    changes: List[TargetChange] = []
    notes: List[str] = []  # what was deliberately left alone, and why
    target: TargetOut


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


class BuildOut(BaseModel):
    version: str  # "0.1.0", "0.1.0+689fbf7", "0.1.0+689fbf7.local[.dirty]" or "dev"
    commit: str   # full commit ID, or "" for a dev build
    built: str    # UTC, ISO 8601, or "" for a dev build


class MetaOut(BaseModel):
    build: BuildOut


class BenchmarkBehaviorConfig(BaseModel):
    # Minutes to keep concurrent worker pools warm after a run completes.
    # 0 = Manual only (no automatic teardown).
    concurrent_pool_retention_minutes: int = 30


class SettingsOut(BaseModel):
    benchmark_behavior: Optional[BenchmarkBehaviorConfig] = None
    # Private address of the Redpanda cluster manager. In a PUT, None leaves
    # the stored address alone and "" clears it.
    cluster_manager_address: Optional[str] = None


class NetworkOut(BaseModel):
    """This install's network. Empty values mean unknown."""
    cloud: str = ""
    region: str = ""
    vpc_id: str = ""
    caller_cidrs: list[str] = []


class ClusterManagerTestIn(BaseModel):
    # The address as typed; None tests the saved one.
    address: Optional[str] = None


class ClusterManagerNetwork(BaseModel):
    cloud: str = ""
    region: str = ""
    vpc_id: str = ""


class ClusterManagerTestOut(BaseModel):
    success: bool
    address: str
    # not-resolving, refused, timeout, not-cluster-manager, no-address or bad-address.
    failure: Optional[str] = None
    message: str
    theirs: Optional[ClusterManagerNetwork] = None
    ours: NetworkOut
    # True only when cloud and VPC ID match exactly; None when ours is unknown.
    same_network: Optional[bool] = None
    # On failure: what to do, in order.
    steps: list[str] = []


# ---------------------------------------------------------------------------
# Workers
# ---------------------------------------------------------------------------


class WorkerPod(BaseModel):
    name: str
    status: str


class WorkerStatus(BaseModel):
    desired: int
    ready: int
    pods: List[WorkerPod]


class WorkerResources(BaseModel):
    cpu_request_cores: float
    memory_limit_mib: int
