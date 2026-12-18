"""Target CRUD, password handling and delete protection."""
import pytest
from sqlalchemy import text

from tests.conftest import cluster

SASL = dict(
    sasl_enabled=True,
    sasl_mechanism="SCRAM-SHA-256",
    sasl_username="bench",
    sasl_password="s3cret",
)

BYOC_YAML = """job_name: redpandaCloud-prometheus
static_configs:
  - targets: ['console.example.com']
metrics_path: /api/cloud/prometheus/public_metrics
basic_auth:
  username: prometheus
  password: hunter2
"""


@pytest.mark.asyncio
async def test_a_fresh_install_has_no_targets(client):
    resp = await client.get("/api/targets")

    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_create_then_read_a_target(client):
    created = await client.post("/api/targets", json={
        "name": "alpha",
        "zones": ["us-east-1a", "us-east-1b"],
        "cluster": cluster("10.0.0.1:9092,10.0.0.2:9092"),
        "prometheus": {"mode": "self-hosted", "scrape_targets": ["10.0.0.1:9644"]},
    })

    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "alpha"
    assert body["zones"] == ["us-east-1a", "us-east-1b"]
    assert body["cluster"]["bootstrap_servers"] == "10.0.0.1:9092,10.0.0.2:9092"
    assert body["prometheus"]["scrape_targets"] == ["10.0.0.1:9644"]
    assert body["created_at"] and body["updated_at"]

    fetched = await client.get(f"/api/targets/{body['id']}")
    assert fetched.json() == body
    assert [t["name"] for t in (await client.get("/api/targets")).json()] == ["alpha"]


@pytest.mark.asyncio
async def test_names_must_be_unique_and_not_blank(client, make_target):
    await make_target("alpha")

    dup = await client.post("/api/targets", json={"name": " alpha ", "cluster": cluster()})
    blank = await client.post("/api/targets", json={"name": "   ", "cluster": cluster()})

    assert dup.status_code == 409
    assert blank.status_code == 422


@pytest.mark.asyncio
async def test_renaming_onto_another_targets_name_is_refused(client, make_target):
    await make_target("alpha")
    beta = await make_target("beta")

    resp = await client.put(f"/api/targets/{beta['id']}", json={"name": "alpha", "cluster": cluster()})

    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_sasl_password_is_returned_on_read(client, make_target):
    # DriverForm embeds it in the generated driver YAML (see CLAUDE.md).
    target = await make_target("alpha", cluster=cluster(**SASL))

    fetched = (await client.get(f"/api/targets/{target['id']}")).json()

    assert fetched["cluster"]["sasl_password"] == "s3cret"


@pytest.mark.asyncio
async def test_update_without_a_password_keeps_the_stored_one(client, make_target):
    target = await make_target("alpha", cluster=cluster(**SASL))

    resp = await client.put(f"/api/targets/{target['id']}", json={
        "name": "alpha",
        "cluster": cluster("10.9.9.9:9092", **{**SASL, "sasl_password": None}),
    })

    assert resp.status_code == 200
    assert resp.json()["cluster"]["bootstrap_servers"] == "10.9.9.9:9092"
    assert resp.json()["cluster"]["sasl_password"] == "s3cret"


@pytest.mark.asyncio
async def test_update_with_a_password_replaces_it(client, make_target):
    target = await make_target("alpha", cluster=cluster(**SASL))

    resp = await client.put(f"/api/targets/{target['id']}", json={
        "name": "alpha",
        "cluster": cluster(**{**SASL, "sasl_password": "rotated"}),
    })

    assert resp.json()["cluster"]["sasl_password"] == "rotated"


@pytest.mark.asyncio
async def test_byoc_scrape_yaml_is_stored_redacted_and_returned_whole(client, make_target, db):
    target = await make_target("cloud", prometheus={"mode": "byoc", "scrape_yaml": BYOC_YAML})

    stored = (await db.execute(text("SELECT prometheus FROM targets"))).scalar()
    assert "hunter2" not in stored.split('"scrape_yaml_password"')[0]
    assert "__REDACTED__" in stored
    assert "password: hunter2" in target["prometheus"]["scrape_yaml"]


@pytest.mark.asyncio
async def test_byoc_yaml_sent_back_redacted_keeps_the_stored_password(client, make_target):
    target = await make_target("cloud", prometheus={"mode": "byoc", "scrape_yaml": BYOC_YAML})

    resp = await client.put(f"/api/targets/{target['id']}", json={
        "name": "cloud",
        "cluster": cluster(),
        "prometheus": {"mode": "byoc", "scrape_yaml": BYOC_YAML.replace("hunter2", "__REDACTED__")},
    })

    assert "password: hunter2" in resp.json()["prometheus"]["scrape_yaml"]


@pytest.mark.asyncio
async def test_rename_is_visible_and_bumps_updated_at(client, make_target):
    target = await make_target("alpha")

    resp = await client.put(f"/api/targets/{target['id']}", json={"name": "alpha-2", "cluster": cluster()})

    assert resp.json()["name"] == "alpha-2"
    assert resp.json()["updated_at"] >= target["updated_at"]


@pytest.mark.asyncio
async def test_unknown_target_is_404(client):
    assert (await client.get("/api/targets/99")).status_code == 404
    assert (await client.put("/api/targets/99", json={"name": "x", "cluster": cluster()})).status_code == 404
    assert (await client.delete("/api/targets/99")).status_code == 404
    assert (await client.post("/api/targets/99/test-connection")).status_code == 404


@pytest.mark.asyncio
async def test_delete_removes_the_target(client, make_target):
    target = await make_target("alpha")

    resp = await client.delete(f"/api/targets/{target['id']}")

    assert resp.status_code == 204
    assert (await client.get("/api/targets")).json() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["pending", "running"])
async def test_delete_is_refused_while_a_run_is_using_the_target(client, make_target, db, status):
    target = await make_target("alpha")
    await db.execute(text(
        "INSERT INTO runs (status, target_id, target_name) VALUES (:s, :t, 'alpha')"
    ), {"s": status, "t": target["id"]})
    await db.commit()

    resp = await client.delete(f"/api/targets/{target['id']}")

    assert resp.status_code == 409
    assert len((await client.get("/api/targets")).json()) == 1


@pytest.mark.asyncio
async def test_delete_is_refused_while_a_sweep_is_running_on_the_target(client, make_target, db):
    # Between a sweep's runs nothing is pending or running, but more runs are coming.
    target = await make_target("alpha")
    await db.execute(text(
        "INSERT INTO sweeps (name, status, cooldown_seconds, target_id, target_name) "
        "VALUES ('s', 'running', 60, :t, 'alpha')"
    ), {"t": target["id"]})
    await db.commit()

    resp = await client.delete(f"/api/targets/{target['id']}")

    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_delete_is_allowed_once_its_runs_have_finished(client, make_target, db):
    target = await make_target("alpha")
    await db.execute(text(
        "INSERT INTO runs (status, target_id, target_name) VALUES ('completed', :t, 'alpha')"
    ), {"t": target["id"]})
    await db.commit()

    resp = await client.delete(f"/api/targets/{target['id']}")

    assert resp.status_code == 204


@pytest.mark.asyncio
async def test_test_connection_uses_that_targets_cluster(client, make_target, monkeypatch):
    import routers.targets

    seen = []

    class FakeProducer:
        def __init__(self, **kwargs):
            seen.append(kwargs)

        async def start(self):
            return None

        async def stop(self):
            return None

    monkeypatch.setattr(routers.targets, "_new_producer", lambda **kw: FakeProducer(**kw))
    await make_target("alpha", cluster=cluster("alpha-broker:9092"))
    beta = await make_target("beta", cluster=cluster("beta-broker:9092", **SASL))

    resp = await client.post(f"/api/targets/{beta['id']}/test-connection")

    assert resp.json()["success"] is True
    assert [k["bootstrap_servers"] for k in seen] == ["beta-broker:9092"]
    assert seen[0]["sasl_plain_password"] == "s3cret"
    assert seen[0]["security_protocol"] == "SASL_PLAINTEXT"


def _fake_producers(monkeypatch):
    """Replace the Kafka producer; returns the list of kwargs each one was built with."""
    import routers.targets

    seen = []

    class FakeProducer:
        def __init__(self, **kwargs):
            seen.append(kwargs)

        async def start(self):
            return None

        async def stop(self):
            return None

    monkeypatch.setattr(routers.targets, "_new_producer", lambda **kw: FakeProducer(**kw))
    return seen


@pytest.mark.asyncio
async def test_unsaved_settings_can_be_tested_and_nothing_is_saved(client, monkeypatch):
    seen = _fake_producers(monkeypatch)

    resp = await client.post("/api/targets/test-connection", json={"cluster": cluster("new-broker:9092", **SASL)})

    assert resp.status_code == 200
    assert resp.json()["success"] is True
    assert seen[0]["bootstrap_servers"] == "new-broker:9092"
    assert seen[0]["sasl_plain_password"] == "s3cret"
    assert (await client.get("/api/targets")).json() == []


@pytest.mark.asyncio
async def test_testing_an_edit_uses_the_form_settings_and_the_saved_password(client, make_target, monkeypatch):
    seen = _fake_producers(monkeypatch)
    alpha = await make_target("alpha", cluster=cluster("old-broker:9092", **SASL))
    edited = cluster("moved-broker:9092", **{**SASL, "sasl_password": None})

    resp = await client.post("/api/targets/test-connection", json={"cluster": edited, "target_id": alpha["id"]})

    assert resp.json()["success"] is True
    assert seen[0]["bootstrap_servers"] == "moved-broker:9092"
    assert seen[0]["sasl_plain_password"] == "s3cret"
    stored = (await client.get(f"/api/targets/{alpha['id']}")).json()
    assert stored["cluster"]["bootstrap_servers"] == "old-broker:9092"


@pytest.mark.asyncio
async def test_testing_unsaved_settings_for_an_unknown_target_is_404(client, monkeypatch):
    _fake_producers(monkeypatch)

    resp = await client.post("/api/targets/test-connection", json={"cluster": cluster(), "target_id": 999})

    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_a_refused_connection_says_which_security_settings_were_tried(client, monkeypatch):
    import routers.targets
    from aiokafka.errors import KafkaConnectionError

    class RefusingProducer:
        def __init__(self, **kwargs):
            pass

        async def start(self):
            raise KafkaConnectionError("Unable to bootstrap")

        async def stop(self):
            return None

    monkeypatch.setattr(routers.targets, "_new_producer", lambda **kw: RefusingProducer(**kw))

    plain = (await client.post("/api/targets/test-connection", json={"cluster": cluster("b:9092")})).json()
    secured = (await client.post("/api/targets/test-connection", json={
        "cluster": cluster("b:9092", tls_enabled=True, **SASL),
    })).json()

    assert plain["success"] is False
    assert "TLS off" in plain["message"] and "SASL off" in plain["message"]
    assert "TLS on" in secured["message"] and "SASL on" in secured["message"]


@pytest.mark.asyncio
async def test_settings_hold_no_cluster_or_prometheus_config(client):
    got = await client.get("/api/settings")
    put = await client.put("/api/settings", json={
        "benchmark_behavior": {"concurrent_pool_retention_minutes": 5},
    })

    assert got.json()["benchmark_behavior"] == {"concurrent_pool_retention_minutes": 30}
    assert put.json()["benchmark_behavior"] == {"concurrent_pool_retention_minutes": 5}
    assert "cluster" not in got.json() and "prometheus" not in got.json()
    assert (await client.post("/api/settings/test-connection")).status_code in (404, 405)
