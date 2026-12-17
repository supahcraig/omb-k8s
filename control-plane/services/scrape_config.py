"""
Prometheus scrape config for the clusters being benchmarked.

One Kubernetes secret holds the scrape jobs for every target. It is rebuilt
from all targets at startup and whenever a target is created, changed or
deleted. Every series scraped for a target carries omb_target="<name>", which
is what the Grafana dashboard filters on.
"""
import copy
import logging
import re
import time
from typing import Optional

import yaml

logger = logging.getLogger(__name__)

_SCRAPE_SECRET_NAME = "omb-prometheus-additional-scrape-configs"
_SCRAPE_SECRET_KEY = "additional-scrape-configs.yaml"

TARGET_LABEL = "omb_target"
_REDACTED = "__REDACTED__"


class ScrapeConfigError(ValueError):
    """A target's scrape YAML cannot be used. The message is shown to the user."""


def inject_scrape_password(scrape_yaml_str: str, password: str) -> str:
    """Replace the __REDACTED__ sentinel with the actual password."""
    return scrape_yaml_str.replace(_REDACTED, password, 1)


def _self_hosted_targets(stored: dict) -> list[str]:
    return [t.strip() for t in (stored.get("scrape_targets_str") or "").split(",") if t.strip()]


def _byoc_yaml(stored: dict) -> str:
    """The user's scrape YAML with the stored password put back."""
    raw = stored.get("scrape_yaml") or ""
    password = stored.get("scrape_yaml_password")
    if password and _REDACTED in raw:
        return inject_scrape_password(raw, password)
    return raw


def _parse_byoc_jobs(stored: dict) -> list[dict]:
    """Parse a BYOC target's YAML into scrape jobs. One job or a list of jobs."""
    raw = _byoc_yaml(stored)
    if not raw.strip():
        return []
    try:
        parsed = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ScrapeConfigError(f"Scrape config is not valid YAML: {exc}") from exc

    jobs = [parsed] if isinstance(parsed, dict) else parsed
    if not isinstance(jobs, list) or not all(isinstance(j, dict) for j in jobs):
        raise ScrapeConfigError("Scrape config must be a scrape job, or a list of them.")

    names = []
    for job in jobs:
        name = job.get("job_name")
        if not isinstance(name, str) or not name.strip():
            raise ScrapeConfigError("Every scrape job needs a job_name.")
        if name in names:
            raise ScrapeConfigError(f'job_name "{name}" is used more than once in this scrape config.')
        names.append(name)
    return jobs


def _generated_job_name(target_id: int) -> str:
    # By id, not name: unique without escaping, and stable across renames.
    return f"redpanda-target-{target_id}"


def scrape_job_names(target_id: int, stored: Optional[dict]) -> list[str]:
    """Job names this target contributes. Raises ScrapeConfigError for unusable BYOC YAML."""
    if not stored:
        return []
    if stored.get("mode") == "byoc":
        return [job["job_name"] for job in _parse_byoc_jobs(stored)]
    return [_generated_job_name(target_id)] if _self_hosted_targets(stored) else []


def find_job_name_collision(
    target_id: Optional[int], stored: Optional[dict], others: list[dict]
) -> Optional[tuple[str, str]]:
    """Return (job_name, other_target_name) if this config reuses another target's job name.

    `others` are {"id", "name", "prometheus"} dicts; the entry for target_id
    itself is ignored. Prometheus rejects the whole config on a duplicate
    job name, so one collision would stop every target being scraped.
    """
    mine = set(scrape_job_names(target_id or 0, stored))
    if not mine:
        return None
    for other in others:
        if other["id"] == target_id:
            continue
        try:
            theirs = scrape_job_names(other["id"], other.get("prometheus"))
        except ScrapeConfigError:
            continue
        for name in theirs:
            if name in mine:
                return name, other["name"]
    return None


def _target_jobs(target: dict) -> list[dict]:
    """Scrape jobs for one target, each labelled with the target's name."""
    stored = target.get("prometheus")
    if not stored:
        return []
    name = target["name"]

    if stored.get("mode") != "byoc":
        hosts = _self_hosted_targets(stored)
        if not hosts:
            return []
        return [{
            "job_name": _generated_job_name(target["id"]),
            # /public_metrics, not the default /metrics: the internal endpoint is
            # ~10x the series per broker and OOMs Prometheus on larger clusters.
            # The bundled Grafana dashboard only uses the public redpanda_* metrics.
            "metrics_path": "/public_metrics",
            "static_configs": [{"targets": hosts, "labels": {TARGET_LABEL: name}}],
        }]

    jobs = copy.deepcopy(_parse_byoc_jobs(stored))
    for job in jobs:
        static_configs = job.get("static_configs")
        if isinstance(static_configs, list) and static_configs:
            for sc in static_configs:
                if isinstance(sc, dict):
                    sc["labels"] = {**(sc.get("labels") or {}), TARGET_LABEL: name}
        else:
            # No static config to hang a label on (service discovery): relabel instead.
            job["relabel_configs"] = list(job.get("relabel_configs") or []) + [
                {"target_label": TARGET_LABEL, "replacement": name}
            ]
    return jobs


def _build_scrape_yaml(targets: list[dict]) -> str:
    """Return the full (unredacted) scrape YAML for the secret, for all targets.

    `targets` are {"id", "name", "prometheus"} dicts, prometheus being the
    stored config or None. Empty string when there is nothing to scrape,
    which clears the secret.
    """
    jobs: list[dict] = []
    for target in targets:
        try:
            jobs += _target_jobs(target)
        except ScrapeConfigError as exc:
            # Saves are validated, so this is a row edited by hand. Skip it
            # rather than lose every other target's metrics.
            logger.warning("Skipping scrape config of target %r: %s", target.get("name"), exc)
    if not jobs:
        return ""
    return yaml.safe_dump(jobs, sort_keys=False, default_flow_style=False)


def broker_scrape_targets(stored: Optional[dict]) -> list[str]:
    """host:port scrape targets of one target's stored config, for the diagnostic probe."""
    if not stored:
        return []
    hosts = _self_hosted_targets(stored)
    if hosts:
        return hosts
    return re.findall(r"['\"]([^'\"]+:\d+)['\"]", stored.get("scrape_yaml") or "")


async def _sync_scrape_secret(targets: list[dict]) -> None:
    """Patch the additional-scrape-configs secret with the current scrape YAML.

    Silently no-ops on any error so a k8s hiccup never breaks a target save.
    """
    from kubernetes import client as k8s

    from config import settings as app_settings
    from services.k8s_client import get_k8s_clients, run_sync

    scrape_yaml = _build_scrape_yaml(targets)
    try:
        core_api, _, _ = get_k8s_clients()
        body = k8s.V1Secret(string_data={_SCRAPE_SECRET_KEY: scrape_yaml})
        await run_sync(
            core_api.patch_namespaced_secret,
            _SCRAPE_SECRET_NAME,
            app_settings.omb_namespace,
            body,
        )
        logger.info("Synced Prometheus scrape config secret (%d target(s))", len(targets))
    except Exception:
        logger.warning("Could not sync Prometheus scrape config secret — skipping", exc_info=True)


async def load_scrape_targets(db) -> list[dict]:
    """Every target as the {"id", "name", "prometheus"} dict the builders take."""
    import json

    from sqlalchemy import select

    from models import Target

    rows = (await db.execute(select(Target).order_by(Target.id))).scalars().all()
    return [
        {"id": t.id, "name": t.name, "prometheus": json.loads(t.prometheus) if t.prometheus else None}
        for t in rows
    ]


# ---------------------------------------------------------------------------
# When each target's scrape config last changed
#
# Prometheus takes a minute or two to load a changed secret, and until then it
# keeps reporting on the old config. The Targets page uses these times to show
# "waiting" instead of a stale result. In memory only: after a restart nothing
# is waiting, which is right, since the startup sync changes nothing.
# ---------------------------------------------------------------------------

_job_fingerprints: Optional[dict[int, str]] = None  # target id -> its scrape jobs, as last synced
_changed_at: dict[int, float] = {}                  # target id -> epoch seconds of its last change


def _now() -> float:
    return time.time()


def reset_change_tracking() -> None:
    global _job_fingerprints
    _job_fingerprints = None
    _changed_at.clear()


def _note_scrape_config(targets: list[dict]) -> None:
    """Record which targets' scrape jobs differ from the previous sync."""
    global _job_fingerprints
    current = {t["id"]: _build_scrape_yaml([t]) for t in targets}
    if _job_fingerprints is not None:
        for target_id, fingerprint in current.items():
            if fingerprint and _job_fingerprints.get(target_id) != fingerprint:
                _changed_at[target_id] = _now()
    for target_id in list(_changed_at):
        if target_id not in current:
            del _changed_at[target_id]
    _job_fingerprints = current


def scrape_config_changed_at(target_id: int) -> Optional[float]:
    """Epoch seconds when this target's scrape jobs last changed, if since startup."""
    return _changed_at.get(target_id)


async def sync_scrape_secret_from_db(db) -> None:
    """Rebuild the scrape config secret from every target in the DB.

    Called at startup, so a pod restart picks up whatever was saved, and after
    every target create, update and delete.
    """
    targets = await load_scrape_targets(db)
    _note_scrape_config(targets)
    await _sync_scrape_secret(targets)
