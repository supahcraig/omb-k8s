import asyncio
from types import SimpleNamespace

from services.node_zones import fetch_node_zones, zones_by_node


def _node(name, labels):
    return SimpleNamespace(metadata=SimpleNamespace(name=name, labels=labels))


def test_maps_each_node_to_its_zone_label():
    nodes = [
        _node("ip-10-0-2-41.ec2.internal", {"topology.kubernetes.io/zone": "us-east-1a"}),
        _node("ip-10-0-3-97.ec2.internal", {"topology.kubernetes.io/zone": "us-east-1b"}),
    ]

    assert zones_by_node(nodes) == {
        "ip-10-0-2-41.ec2.internal": "us-east-1a",
        "ip-10-0-3-97.ec2.internal": "us-east-1b",
    }


def test_node_without_a_zone_label_is_left_out():
    nodes = [_node("bare-node", {"kubernetes.io/hostname": "bare-node"}), _node("no-labels", None)]

    assert zones_by_node(nodes) == {}


def test_fetch_returns_empty_when_nodes_cannot_be_listed():
    class ForbiddenApi:
        def list_node(self, **kwargs):
            raise RuntimeError("403 Forbidden: nodes is forbidden")

    assert asyncio.run(fetch_node_zones(ForbiddenApi())) == {}


def test_fetch_returns_zones_from_the_api():
    class Api:
        def list_node(self, **kwargs):
            return SimpleNamespace(items=[_node("n1", {"topology.kubernetes.io/zone": "us-central1-b"})])

    assert asyncio.run(fetch_node_zones(Api())) == {"n1": "us-central1-b"}
