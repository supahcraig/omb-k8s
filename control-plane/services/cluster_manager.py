"""Read-only client for the Redpanda cluster manager.

The cluster manager's API has no login and can bring clusters up and down, so
this module only ever sends GET. `_get` is the single place a request is made;
do not add another verb here or call the cluster manager from anywhere else.
"""
import logging
import socket
from typing import Any, Optional
from urllib.parse import quote, urlsplit

import httpx

from config import settings

logger = logging.getLogger(__name__)

# The address is private and nearby: a slow answer means it is not reachable.
TIMEOUT_SECONDS = 5.0

# Replaced in tests with a stand-in; None means a real network connection.
_transport: Optional[httpx.AsyncBaseTransport] = None

WHERE_TO_FIND_IT = "the cluster manager, Settings, API callers"


class ClusterManagerError(Exception):
    """A call to the cluster manager failed.

    `kind` is not-resolving, refused, timeout or not-cluster-manager.
    """

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


def tidy_address(raw: Optional[str]) -> str:
    """Normalise a typed address: add http:// when there is no scheme, drop trailing slashes.

    Returns "" for nothing typed. Raises ValueError for something that cannot be
    a cluster manager address.
    """
    address = (raw or "").strip()
    if not address:
        return ""
    if "://" not in address:
        address = "http://" + address
    address = address.rstrip("/")
    if any(ch.isspace() for ch in address):
        raise ValueError("The address must not contain spaces.")
    parts = urlsplit(address)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError("The address must start with http:// or https://.")
    if not parts.netloc:
        raise ValueError("The address has no host.")
    return scheme + address[len(parts.scheme):]


def our_network() -> dict:
    """This install's network, as passed in by `make deploy`. Empty values mean unknown."""
    cidrs = [c.strip() for c in (settings.omb_caller_cidrs or "").split(",")]
    return {
        "cloud": (settings.omb_cloud or "").strip(),
        "region": (settings.omb_region or "").strip(),
        "vpc_id": (settings.omb_vpc_id or "").strip(),
        "caller_cidrs": [c for c in cidrs if c],
    }


# A private address on AWS is an internal load balancer's name, which takes a few
# minutes to resolve after the cluster manager first shows it.
MAY_NOT_BE_WORKING_YET = (
    "If the address appeared in the cluster manager only minutes ago, it may not be working yet: "
    "wait a few minutes and test again."
)

# What a failed lookup says when its socket.gaierror is not in the chain:
# glibc (the control plane's image), macOS, and glibc's temporary failure.
_LOOKUP_FAILURE_WORDS = (
    "name or service not known",
    "nodename nor servname",
    "temporary failure in name resolution",
)


def _is_lookup_failure(exc: BaseException) -> bool:
    """True when the name in the address did not resolve.

    httpx raises ConnectError caused by httpcore.ConnectError caused by
    socket.gaierror; match the message too in case the chain is lost.
    """
    seen = set()
    current: Optional[BaseException] = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, socket.gaierror):
            return True
        current = current.__cause__ or current.__context__
    text = str(exc).lower()
    return any(words in text for words in _LOOKUP_FAILURE_WORDS)


def _not_resolving(base: str) -> str:
    host = urlsplit(base).hostname or base
    return (
        f"{host} is not found yet. A cluster manager's private address takes a few minutes to start "
        "working after it first appears there. Wait two or three minutes and test again. "
        "If it is still not found after ten minutes, check that the address was copied whole."
    )


async def _get(base: str, path: str) -> Any:
    """GET {base}{path} and return the parsed JSON. The only request this module makes."""
    url = f"{base}{path}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=_transport) as client:
            resp = await client.get(url)
    except httpx.TimeoutException:
        raise ClusterManagerError(
            "timeout", f"{base} timed out after {TIMEOUT_SECONDS:g} seconds. {MAY_NOT_BE_WORKING_YET}"
        )
    except httpx.ConnectError as exc:
        if _is_lookup_failure(exc):
            raise ClusterManagerError("not-resolving", _not_resolving(base))
        raise ClusterManagerError(
            "refused",
            f"The connection to {base} was refused or could not be made ({exc}). {MAY_NOT_BE_WORKING_YET}",
        )
    except httpx.HTTPError as exc:
        raise ClusterManagerError("refused", f"The request to {base} failed ({exc}). {MAY_NOT_BE_WORKING_YET}")

    if resp.status_code != 200:
        raise ClusterManagerError(
            "not-cluster-manager",
            f"{base} answered, but it is not a cluster manager ({path} returned HTTP {resp.status_code}).",
        )
    try:
        return resp.json()
    except ValueError:
        raise ClusterManagerError(
            "not-cluster-manager",
            f"{base} answered, but it is not a cluster manager ({path} did not return JSON).",
        )


async def fetch_meta(base: str) -> dict:
    """The cluster manager's own description of where it runs."""
    meta = await _get(base, "/api/meta")
    if not isinstance(meta, dict) or "cloud" not in meta or "vpc_id" not in meta:
        raise ClusterManagerError(
            "not-cluster-manager",
            f"{base} answered, but it is not a cluster manager (/api/meta has no cloud or vpc_id).",
        )
    return meta


def split_list(value: Any) -> list:
    """The cluster manager sends seed brokers and scrape targets as comma-separated strings."""
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def cluster_zones(cluster: dict) -> list:
    """The zones a cluster's machines are in: one, three, or none while it holds none.

    The cluster manager sends them as `zones`. One from before multi-zone
    clusters sends only `zone` (may be null), so fall back to that when the
    `zones` key is missing altogether. A present `zones` always wins.
    """
    if "zones" in cluster:
        zones = cluster.get("zones") or []
        if not isinstance(zones, list):
            return []
        return [str(z).strip() for z in zones if z and str(z).strip()]
    zone = str(cluster.get("zone") or "").strip()
    return [zone] if zone else []


async def list_clusters(base: str) -> list:
    """The cluster manager's clusters. Each has id, name, state and zones (see cluster_zones)."""
    clusters = await _get(base, "/api/clusters")
    if not isinstance(clusters, list) or not all(isinstance(c, dict) and "id" in c for c in clusters):
        raise ClusterManagerError(
            "not-cluster-manager",
            f"{base} answered, but it is not a cluster manager (/api/clusters is not a list of clusters).",
        )
    return clusters


async def fetch_connection(base: str, cluster_id: str) -> dict:
    """How to reach one cluster: seed_brokers and scrape_targets as lists (either may be empty)."""
    conn = await _get(base, f"/api/clusters/{quote(str(cluster_id), safe='')}/connection")
    if not isinstance(conn, dict):
        raise ClusterManagerError(
            "not-cluster-manager",
            f"{base} answered, but it is not a cluster manager (its connection details are not an object).",
        )
    return {
        "seed_brokers": split_list(conn.get("seed_brokers")),
        "scrape_targets": split_list(conn.get("scrape_targets")),
    }


class ClusterUnusable(Exception):
    """The cluster manager answered, but the cluster is gone, not running, or has no brokers yet."""


async def fetch_running_cluster(base: str, cluster_id: str) -> tuple:
    """A running cluster and its connection details, as (cluster, connection).

    Raises ClusterManagerError when the cluster manager cannot be used and
    ClusterUnusable when the cluster itself cannot.
    """
    clusters = await list_clusters(base)
    cluster = next((c for c in clusters if str(c["id"]) == str(cluster_id)), None)
    if cluster is None:
        raise ClusterUnusable(f"Cluster {cluster_id} is no longer in the cluster manager.")
    name = cluster.get("name") or cluster_id
    state = str(cluster.get("state") or "unknown")
    if state != "running":
        raise ClusterUnusable(f'Cluster "{name}" is not running (it is {state}).')
    connection = await fetch_connection(base, cluster_id)
    if not connection["seed_brokers"]:
        raise ClusterUnusable(
            f'Cluster "{name}" has no seed brokers yet. It may still be starting; try again in a minute.'
        )
    return cluster, connection


def _steps(ours: dict) -> list:
    """What to do when the cluster manager cannot be reached, in order."""
    cidrs = ours["caller_cidrs"]
    steps = [
        f"Check the address is the private one shown in {WHERE_TO_FIND_IT}.",
        (
            f"Add these ranges as callers in {WHERE_TO_FIND_IT}: {', '.join(cidrs)}."
            if cidrs else
            f"Add this install's ranges as callers in {WHERE_TO_FIND_IT}. "
            "They are listed under This install's network."
        ),
        "If a caller was just added, wait a minute or two and test again.",
    ]
    if ours["cloud"] == "gcp":
        region = f" This install is in {ours['region']}." if ours["region"] else ""
        steps.append(
            "Confirm the cluster manager and this install are in the same region: "
            f"on GCP its private address only answers callers in its own region.{region}"
        )
    return steps


def _result(address: str, ours: dict, *, success: bool, message: str, failure: Optional[str] = None,
            theirs: Optional[dict] = None, same_network: Optional[bool] = None, steps: Optional[list] = None) -> dict:
    return {
        "success": success, "address": address, "failure": failure, "message": message,
        "theirs": theirs, "ours": ours, "same_network": same_network, "steps": steps or [],
    }


async def check_link(raw_address: Optional[str]) -> dict:
    """Call the cluster manager's /api/meta and describe the outcome for the Settings page."""
    ours = our_network()
    try:
        address = tidy_address(raw_address)
    except ValueError as exc:
        return _result((raw_address or "").strip(), ours, success=False, failure="bad-address", message=str(exc))
    if not address:
        return _result("", ours, success=False, failure="no-address",
                       message=f"Enter the cluster manager address first. It is shown in {WHERE_TO_FIND_IT}.")

    try:
        meta = await fetch_meta(address)
    except ClusterManagerError as exc:
        logger.info("Cluster manager test failed (%s): %s", exc.kind, exc.message)
        return _result(address, ours, success=False, failure=exc.kind, message=exc.message, steps=_steps(ours))

    theirs = {key: str(meta.get(key) or "") for key in ("cloud", "region", "vpc_id")}
    if not ours["cloud"] or not ours["vpc_id"]:
        same, message = None, (
            "The cluster manager answered. This install's own network is unknown, "
            "so the two cannot be compared."
        )
    elif theirs["cloud"] == ours["cloud"] and theirs["vpc_id"] == ours["vpc_id"]:
        same, message = True, "The cluster manager answered, and it is on the same network as this install."
    else:
        same, message = False, (
            "The cluster manager answered. Its cloud or VPC ID differs from this install's. "
            "That is expected if the two networks are peered, or if the two tools write the same VPC's ID differently."
        )
    return _result(address, ours, success=True, message=message, theirs=theirs, same_network=same)
