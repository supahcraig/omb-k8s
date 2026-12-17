"""Test connection on a saved target also fetches its metrics endpoint directly."""
import pytest

from tests.conftest import cluster

BYOC_YAML = """\
- job_name: cloud
  static_configs:
    - targets:
        - console.example.com
  metrics_path: /api/cloud/prometheus/public_metrics
  basic_auth:
    username: prometheus
    password: s3cret-pw
  scheme: https
"""


class FakeResponse:
    def __init__(self, status_code, text=""):
        self.status_code = status_code
        self.text = text


@pytest.fixture
def probes(monkeypatch):
    """Fake the Kafka producer and the metrics HTTP call. Returns the HTTP calls made."""
    import routers.targets
    import services.scrape_probe

    class FakeProducer:
        def __init__(self, **kwargs):
            pass

        async def start(self):
            return None

        async def stop(self):
            return None

    calls = []
    state = {"response": FakeResponse(200, "# HELP redpanda_x\nredpanda_x 1\n")}

    async def fake_get(url, auth, verify):
        calls.append({"url": url, "auth": auth, "verify": verify})
        if isinstance(state["response"], Exception):
            raise state["response"]
        return state["response"]

    monkeypatch.setattr(routers.targets, "_new_producer", lambda **kw: FakeProducer(**kw))
    monkeypatch.setattr(services.scrape_probe, "_http_get", fake_get)
    calls_and_state = type("Probes", (), {"calls": calls, "state": state})
    return calls_and_state


async def _test(client, target):
    return (await client.post(f"/api/targets/{target['id']}/test-connection")).json()


@pytest.mark.asyncio
async def test_a_target_without_scrape_config_reports_metrics_as_not_set_up(client, make_target, probes):
    alpha = await make_target("alpha")

    body = await _test(client, alpha)

    assert body["success"] is True
    assert body["metrics"]["success"] is None
    assert probes.calls == []


@pytest.mark.asyncio
async def test_byoc_metrics_are_fetched_the_way_prometheus_would(client, make_target, probes):
    alpha = await make_target("alpha", prometheus={"mode": "byoc", "scrape_yaml": BYOC_YAML})

    body = await _test(client, alpha)

    assert probes.calls == [{
        "url": "https://console.example.com/api/cloud/prometheus/public_metrics",
        "auth": ("prometheus", "s3cret-pw"),
        "verify": True,
    }]
    assert body["metrics"]["success"] is True


@pytest.mark.asyncio
async def test_self_hosted_metrics_are_fetched_from_each_broker(client, make_target, probes):
    alpha = await make_target("alpha", prometheus={"mode": "self-hosted", "scrape_targets": ["a:9644", "b:9644"]})

    body = await _test(client, alpha)

    assert [c["url"] for c in probes.calls] == ["http://a:9644/public_metrics", "http://b:9644/public_metrics"]
    assert body["metrics"]["success"] is True


@pytest.mark.asyncio
async def test_rejected_credentials_are_named_as_such(client, make_target, probes):
    alpha = await make_target("alpha", prometheus={"mode": "byoc", "scrape_yaml": BYOC_YAML})
    probes.state["response"] = FakeResponse(401)

    body = await _test(client, alpha)

    assert body["success"] is True  # the brokers are fine
    assert body["metrics"]["success"] is False
    assert "401" in body["metrics"]["message"] and "password" in body["metrics"]["message"]
    assert "s3cret-pw" not in body["metrics"]["message"]


@pytest.mark.asyncio
async def test_an_endpoint_that_cannot_be_reached_fails_with_the_reason(client, make_target, probes):
    alpha = await make_target("alpha", prometheus={"mode": "self-hosted", "scrape_targets": ["a:9644"]})
    probes.state["response"] = OSError("connection refused")

    body = await _test(client, alpha)

    assert body["metrics"]["success"] is False
    assert "a:9644" in body["metrics"]["message"] and "connection refused" in body["metrics"]["message"]


@pytest.mark.asyncio
async def test_a_page_with_no_redpanda_metrics_is_not_a_pass(client, make_target, probes):
    alpha = await make_target("alpha", prometheus={"mode": "self-hosted", "scrape_targets": ["a:9644"]})
    probes.state["response"] = FakeResponse(200, "<html>login</html>")

    body = await _test(client, alpha)

    assert body["metrics"]["success"] is False
    assert "no Redpanda metrics" in body["metrics"]["message"]


@pytest.mark.asyncio
async def test_testing_unsaved_form_settings_does_not_touch_metrics(client, probes):
    body = (await client.post("/api/targets/test-connection", json={"cluster": cluster()})).json()

    assert "metrics" not in body
    assert probes.calls == []
