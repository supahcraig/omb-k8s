"""
Which availability zone each cluster node is in.

Nodes are cluster-scoped, so reading them needs the read-only nodes
ClusterRole (omb-control-plane-nodes-<namespace>) from the chart. Without it every zone is simply unknown.
"""
import logging

from services.k8s_client import run_sync

logger = logging.getLogger(__name__)

# Set by the kubelet on AWS, Azure and GCP alike.
ZONE_LABEL = "topology.kubernetes.io/zone"


def zones_by_node(nodes) -> dict[str, str]:
    """Map node name -> zone for every node that carries the zone label."""
    out = {}
    for node in nodes:
        zone = (node.metadata.labels or {}).get(ZONE_LABEL)
        if zone:
            out[node.metadata.name] = zone
    return out


async def fetch_node_zones(core_api) -> dict[str, str]:
    """List nodes and return name -> zone. Empty if nodes cannot be read."""
    try:
        node_list = await run_sync(core_api.list_node, _request_timeout=(5.0, 15.0))
    except Exception as exc:
        logger.warning("Could not list nodes, worker zones will be unknown: %s", exc)
        return {}
    return zones_by_node(node_list.items)
