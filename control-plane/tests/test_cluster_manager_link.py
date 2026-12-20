"""Part 1 of the cluster manager link: this install's network, the stored address, and Test."""
import httpx
import pytest

from tests.conftest import ClusterManagerStandIn

BASE = ClusterManagerStandIn.BASE


@pytest.fixture
def our_network(monkeypatch):
    """Give the control plane the network values `make deploy` passes in."""
    import config

    def _set(cloud="aws", region="us-east-1", vpc_id="vpc-0aaa", cidrs="10.0.2.0/24,10.0.3.0/24"):
        monkeypatch.setattr(config.settings, "omb_cloud", cloud)
        monkeypatch.setattr(config.settings, "omb_region", region)
        monkeypatch.setattr(config.settings, "omb_vpc_id", vpc_id)
        monkeypatch.setattr(config.settings, "omb_caller_cidrs", cidrs)

    _set()
    return _set


async def run_test(client, address=BASE):
    resp = await client.post("/api/settings/cluster-manager/test", json={"address": address})
    assert resp.status_code == 200, resp.text
    return resp.json()


# --- this install's network -------------------------------------------------


def test_settings_load_with_no_network_values_in_the_environment(monkeypatch):
    import config

    for name in ("OMB_CLOUD", "OMB_REGION", "OMB_VPC_ID", "OMB_CALLER_CIDRS"):
        monkeypatch.delenv(name, raising=False)

    fresh = config.Settings()

    assert (fresh.omb_cloud, fresh.omb_region, fresh.omb_vpc_id, fresh.omb_caller_cidrs) == ("", "", "", "")


@pytest.mark.asyncio
async def test_network_is_reported_as_empty_when_nothing_was_passed_in(client, our_network):
    our_network(cloud="", region="", vpc_id="", cidrs="")

    resp = await client.get("/api/settings/network")

    assert resp.status_code == 200
    assert resp.json() == {"cloud": "", "region": "", "vpc_id": "", "caller_cidrs": []}


@pytest.mark.asyncio
async def test_network_lists_each_caller_range_separately(client, our_network):
    our_network(cidrs=" 10.0.2.0/24, 10.0.3.0/24 ,")

    body = (await client.get("/api/settings/network")).json()

    assert body == {
        "cloud": "aws", "region": "us-east-1", "vpc_id": "vpc-0aaa",
        "caller_cidrs": ["10.0.2.0/24", "10.0.3.0/24"],
    }


# --- the stored address -----------------------------------------------------


@pytest.mark.parametrize("typed, stored", [
    ("10.3.0.9", "http://10.3.0.9"),
    ("http://10.3.0.9/", "http://10.3.0.9"),
    ("  http://10.3.0.9//  ", "http://10.3.0.9"),
    ("https://cm.internal", "https://cm.internal"),
    ("HTTP://10.3.0.9", "http://10.3.0.9"),
    ("10.3.0.9:8080/", "http://10.3.0.9:8080"),
    ("", ""),
    ("   ", ""),
])
def test_address_is_tidied(typed, stored):
    from services.cluster_manager import tidy_address

    assert tidy_address(typed) == stored


@pytest.mark.parametrize("typed", ["ftp://10.3.0.9", "http://10.3.0.9 extra", "http://"])
def test_an_address_that_cannot_be_a_cluster_manager_is_refused(typed):
    from services.cluster_manager import tidy_address

    with pytest.raises(ValueError):
        tidy_address(typed)


@pytest.mark.asyncio
async def test_address_starts_empty_and_is_saved_tidied(client):
    assert (await client.get("/api/settings")).json()["cluster_manager_address"] == ""

    resp = await client.put("/api/settings", json={"cluster_manager_address": "10.3.0.9/"})

    assert resp.status_code == 200
    assert resp.json()["cluster_manager_address"] == "http://10.3.0.9"
    assert (await client.get("/api/settings")).json()["cluster_manager_address"] == "http://10.3.0.9"


@pytest.mark.asyncio
async def test_saving_other_settings_leaves_the_address_alone(client):
    await client.put("/api/settings", json={"cluster_manager_address": "10.3.0.9"})

    await client.put("/api/settings", json={"benchmark_behavior": {"concurrent_pool_retention_minutes": 5}})

    assert (await client.get("/api/settings")).json()["cluster_manager_address"] == "http://10.3.0.9"


@pytest.mark.asyncio
async def test_address_can_be_cleared(client):
    await client.put("/api/settings", json={"cluster_manager_address": "10.3.0.9"})

    await client.put("/api/settings", json={"cluster_manager_address": ""})

    assert (await client.get("/api/settings")).json()["cluster_manager_address"] == ""


@pytest.mark.asyncio
async def test_a_bad_address_is_refused_at_save(client):
    resp = await client.put("/api/settings", json={"cluster_manager_address": "ftp://10.3.0.9"})

    assert resp.status_code == 422
    assert (await client.get("/api/settings")).json()["cluster_manager_address"] == ""


# --- Test -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_success_on_the_same_network(client, cluster_manager, our_network):
    result = await run_test(client)

    assert result["success"] is True
    assert result["same_network"] is True
    assert "same network" in result["message"].lower()
    assert result["theirs"] == {"cloud": "aws", "region": "us-east-1", "vpc_id": "vpc-0aaa"}
    assert result["ours"]["vpc_id"] == "vpc-0aaa"
    assert result["steps"] == []
    assert cluster_manager.requests == [("GET", f"{BASE}/api/meta")]


@pytest.mark.asyncio
async def test_success_on_a_different_network_shows_both_and_is_not_an_error(client, cluster_manager, our_network):
    cluster_manager.responses["/api/meta"]["vpc_id"] = "vpc-0bbb"

    result = await run_test(client)

    assert result["success"] is True
    assert result["same_network"] is False
    assert result["failure"] is None
    assert "same network" not in result["message"].lower()
    assert "peered" in result["message"]
    assert result["theirs"]["vpc_id"] == "vpc-0bbb" and result["ours"]["vpc_id"] == "vpc-0aaa"


@pytest.mark.asyncio
async def test_same_vpc_id_on_another_cloud_is_not_the_same_network(client, cluster_manager, our_network):
    cluster_manager.responses["/api/meta"]["cloud"] = "gcp"

    assert (await run_test(client))["same_network"] is False


@pytest.mark.asyncio
async def test_success_when_our_own_network_is_unknown_makes_no_claim(client, cluster_manager, our_network):
    our_network(cloud="", region="", vpc_id="", cidrs="")

    result = await run_test(client)

    assert result["success"] is True
    assert result["same_network"] is None
    assert "same network" not in result["message"].lower()


@pytest.mark.asyncio
async def test_refused_connection_says_what_to_do_in_order(client, cluster_manager, our_network):
    cluster_manager.fail = httpx.ConnectError("Connection refused")

    result = await run_test(client)

    assert result["success"] is False
    assert result["failure"] == "refused"
    assert "refused" in result["message"]
    steps = result["steps"]
    assert "private" in steps[0] and "Settings, API callers" in steps[0]
    assert "10.0.2.0/24" in steps[1] and "10.0.3.0/24" in steps[1]
    assert "minute or two" in steps[2]
    assert len(steps) == 3  # the region step is for GCP only


@pytest.mark.asyncio
async def test_timeout_is_reported_as_a_timeout(client, cluster_manager, our_network):
    cluster_manager.fail = httpx.ConnectTimeout("timed out")

    result = await run_test(client)

    assert result["success"] is False
    assert result["failure"] == "timeout"
    assert "timed out" in result["message"]
    assert len(result["steps"]) == 3


def lookup_failure(message="[Errno -2] Name or service not known", chained=True):
    """The exception httpx raises when a name does not resolve, with the same chain.

    Seen in the control plane's Linux image and on macOS: httpx.ConnectError,
    caused by httpcore.ConnectError, caused by socket.gaierror.
    """
    import socket

    import httpcore

    if not chained:
        return httpx.ConnectError(message)
    try:
        try:
            try:
                raise socket.gaierror(-2, message.split("] ", 1)[-1])
            except socket.gaierror as gai:
                raise httpcore.ConnectError(message) from gai
        except httpcore.ConnectError as core:
            raise httpx.ConnectError(message) from core
    except httpx.ConnectError as exc:
        return exc


PRIVATE = "http://internal-a1b2c3-123456789.us-east-1.elb.amazonaws.com"
NOT_WORKING_YET = "it may not be working yet"


@pytest.mark.asyncio
async def test_a_name_that_does_not_resolve_says_so(client, cluster_manager, our_network):
    cluster_manager.fail = lookup_failure("[Errno 99] some wording no list knows")
    assert isinstance(cluster_manager.fail.__cause__.__cause__, __import__("socket").gaierror)

    result = await run_test(client, PRIVATE)

    assert result["success"] is False
    assert result["failure"] == "not-resolving"
    host = "internal-a1b2c3-123456789.us-east-1.elb.amazonaws.com"
    assert result["message"].startswith(f"{host} is not found yet.")
    assert "takes a few minutes" in result["message"]
    assert "two or three minutes" in result["message"]
    assert "copied whole" in result["message"]
    assert "refused" not in result["message"]
    assert len(result["steps"]) == 3


@pytest.mark.parametrize("message", [
    "[Errno -2] Name or service not known",
    "[Errno 8] nodename nor servname provided, or not known",
    "[Errno -3] Temporary failure in name resolution",
])
@pytest.mark.asyncio
async def test_a_lookup_failure_is_found_by_its_message_when_the_chain_is_missing(
        client, cluster_manager, our_network, message):
    cluster_manager.fail = lookup_failure(message, chained=False)
    assert cluster_manager.fail.__cause__ is None and cluster_manager.fail.__context__ is None

    result = await run_test(client, PRIVATE)

    assert result["failure"] == "not-resolving"


@pytest.mark.asyncio
async def test_refused_says_a_new_address_may_not_be_working_yet(client, cluster_manager, our_network):
    cluster_manager.fail = httpx.ConnectError("Connection refused")

    message = (await run_test(client))["message"]

    assert "refused" in message
    assert message.endswith(
        "If the address appeared in the cluster manager only minutes ago, it may not be working yet: "
        "wait a few minutes and test again."
    )


@pytest.mark.parametrize("fail", [httpx.ConnectTimeout("timed out"), httpx.ReadTimeout("timed out")])
@pytest.mark.asyncio
async def test_a_timeout_says_a_new_address_may_not_be_working_yet(client, cluster_manager, our_network, fail):
    cluster_manager.fail = fail

    message = (await run_test(client))["message"]

    assert "timed out" in message and NOT_WORKING_YET in message


@pytest.mark.asyncio
async def test_a_name_that_does_not_resolve_has_no_extra_line(client, cluster_manager, our_network):
    cluster_manager.fail = lookup_failure()

    message = (await run_test(client, PRIVATE))["message"]

    assert NOT_WORKING_YET not in message


@pytest.mark.asyncio
async def test_on_gcp_the_last_step_is_the_region(client, cluster_manager, our_network):
    our_network(cloud="gcp", region="us-central1", vpc_id="x", cidrs="10.1.0.0/24,10.8.0.0/14")
    cluster_manager.fail = httpx.ReadTimeout("timed out")

    steps = (await run_test(client))["steps"]

    assert len(steps) == 4
    assert "same region" in steps[3] and "us-central1" in steps[3]


@pytest.mark.asyncio
async def test_failure_with_unknown_ranges_points_at_the_settings_section(client, cluster_manager, our_network):
    our_network(cloud="", region="", vpc_id="", cidrs="")
    cluster_manager.fail = httpx.ConnectError("Connection refused")

    steps = (await run_test(client))["steps"]

    assert "This install's network" in steps[1]


@pytest.mark.parametrize("reply", [
    httpx.Response(200, text="<html>nginx</html>"),
    httpx.Response(200, json={"hello": "world"}),
    httpx.Response(200, json=["a", "list"]),
    httpx.Response(404, json={"detail": "Not Found"}),
    httpx.Response(500, text="boom"),
])
@pytest.mark.asyncio
async def test_a_reply_that_is_not_a_cluster_manager(client, cluster_manager, our_network, reply):
    cluster_manager.responses["/api/meta"] = reply

    result = await run_test(client)

    assert result["success"] is False
    assert result["failure"] == "not-cluster-manager"
    assert "not a cluster manager" in result["message"]
    assert "private" in result["steps"][0]


@pytest.mark.asyncio
async def test_the_typed_address_is_tidied_before_it_is_tested(client, cluster_manager, our_network):
    result = await run_test(client, address="10.3.0.9/")

    assert result["success"] is True
    assert result["address"] == BASE
    assert cluster_manager.requests == [("GET", f"{BASE}/api/meta")]


@pytest.mark.asyncio
async def test_with_no_address_typed_the_saved_one_is_tested(client, cluster_manager, our_network):
    await client.put("/api/settings", json={"cluster_manager_address": BASE})

    resp = await client.post("/api/settings/cluster-manager/test", json={})

    assert resp.json()["success"] is True
    assert cluster_manager.requests == [("GET", f"{BASE}/api/meta")]


@pytest.mark.asyncio
async def test_with_no_address_at_all_nothing_is_called(client, cluster_manager, our_network):
    result = await run_test(client, address="")

    assert result["success"] is False
    assert result["failure"] == "no-address"
    assert cluster_manager.requests == []


@pytest.mark.asyncio
async def test_a_bad_typed_address_is_reported_not_called(client, cluster_manager, our_network):
    result = await run_test(client, address="ftp://10.3.0.9")

    assert result["success"] is False
    assert result["failure"] == "bad-address"
    assert cluster_manager.requests == []


def test_the_client_can_only_send_get():
    """The cluster manager's API has no login and can destroy clusters: reads only."""
    import inspect

    import services.cluster_manager as cm

    source = inspect.getsource(cm)
    for verb in (".post(", ".put(", ".patch(", ".delete(", ".request(", '"POST"', '"PUT"', '"DELETE"', '"PATCH"'):
        assert verb not in source, f"services/cluster_manager.py must not use {verb}"
