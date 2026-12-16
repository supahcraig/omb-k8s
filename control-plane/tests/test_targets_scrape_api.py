"""The scrape secret is rebuilt on every target change, and bad scrape YAML is refused at save."""
import pytest
import yaml

from tests.conftest import cluster


def self_hosted(*hosts):
    return {"mode": "self-hosted", "scrape_targets": list(hosts)}


def byoc(job_name):
    return {"mode": "byoc", "scrape_yaml": f"job_name: {job_name}\nstatic_configs:\n  - targets: ['c:443']\n"}


def last_sync(client):
    """Job name -> omb_target labels, from the most recent secret sync."""
    jobs = yaml.safe_load(client.synced_scrape_yaml[-1]) or []
    return {j["job_name"]: [sc["labels"]["omb_target"] for sc in j["static_configs"]] for j in jobs}


@pytest.mark.asyncio
async def test_secret_is_rebuilt_from_all_targets_on_create_update_and_delete(client, make_target):
    alpha = await make_target("alpha", prometheus=self_hosted("a:9644"))
    assert last_sync(client) == {f"redpanda-target-{alpha['id']}": ["alpha"]}

    beta = await make_target("beta", prometheus=byoc("cloud-beta"))
    assert last_sync(client) == {f"redpanda-target-{alpha['id']}": ["alpha"], "cloud-beta": ["beta"]}

    # A rename changes the label on that target's series.
    await client.put(f"/api/targets/{alpha['id']}", json={
        "name": "alpha-renamed", "cluster": cluster(), "prometheus": self_hosted("a:9644"),
    })
    assert last_sync(client) == {f"redpanda-target-{alpha['id']}": ["alpha-renamed"], "cloud-beta": ["beta"]}

    await client.delete(f"/api/targets/{beta['id']}")
    assert last_sync(client) == {f"redpanda-target-{alpha['id']}": ["alpha-renamed"]}
    assert len(client.synced_scrape_yaml) == 4


@pytest.mark.asyncio
async def test_removing_the_last_scrape_config_clears_the_secret(client, make_target):
    alpha = await make_target("alpha", prometheus=self_hosted("a:9644"))

    await client.put(f"/api/targets/{alpha['id']}", json={"name": "alpha", "cluster": cluster(), "prometheus": None})

    assert client.synced_scrape_yaml[-1] == ""


@pytest.mark.asyncio
async def test_a_job_name_used_by_another_target_is_refused_on_create(client, make_target):
    await make_target("cloud-a", prometheus=byoc("shared"))

    resp = await client.post("/api/targets", json={
        "name": "cloud-b", "cluster": cluster(), "prometheus": byoc("shared"),
    })

    assert resp.status_code == 422
    assert "shared" in resp.json()["detail"] and "cloud-a" in resp.json()["detail"]
    assert [t["name"] for t in (await client.get("/api/targets")).json()] == ["cloud-a"]


@pytest.mark.asyncio
async def test_a_job_name_used_by_another_target_is_refused_on_update(client, make_target):
    alpha = await make_target("alpha", prometheus=self_hosted("a:9644"))
    beta = await make_target("beta", prometheus=byoc("cloud-beta"))

    resp = await client.put(f"/api/targets/{beta['id']}", json={
        "name": "beta", "cluster": cluster(), "prometheus": byoc(f"redpanda-target-{alpha['id']}"),
    })

    assert resp.status_code == 422
    stored = (await client.get(f"/api/targets/{beta['id']}")).json()
    assert "cloud-beta" in stored["prometheus"]["scrape_yaml"]


@pytest.mark.asyncio
async def test_a_target_can_be_saved_again_with_its_own_job_name(client, make_target):
    beta = await make_target("beta", prometheus=byoc("cloud-beta"))

    resp = await client.put(f"/api/targets/{beta['id']}", json={
        "name": "beta", "cluster": cluster("new:9092"), "prometheus": byoc("cloud-beta"),
    })

    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_scrape_yaml_that_cannot_be_parsed_is_refused(client):
    resp = await client.post("/api/targets", json={
        "name": "cloud", "cluster": cluster(),
        "prometheus": {"mode": "byoc", "scrape_yaml": "job_name: [unclosed"},
    })

    assert resp.status_code == 422
    assert "not valid YAML" in resp.json()["detail"]
    assert (await client.get("/api/targets")).json() == []
