"""
Shared test setup.

The app builds its SQLite engine at import time from OMB_DB_PATH, so the path
is pointed at a temp file here, before any app module is imported. Tests that
touch the database take the `db` fixture, which gives them empty tables.
"""
import os
import tempfile

_TMP_DIR = tempfile.mkdtemp(prefix="omb-tests-")
os.environ["OMB_DB_PATH"] = os.path.join(_TMP_DIR, "omb_ui.db")

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402


@pytest_asyncio.fixture
async def db():
    """A fresh, fully initialised database. Yields a session."""
    import database

    await database.engine.dispose()
    if os.path.exists(os.environ["OMB_DB_PATH"]):
        os.remove(os.environ["OMB_DB_PATH"])
    await database.init_db()
    async with database.AsyncSessionLocal() as session:
        yield session
    await database.engine.dispose()


@pytest_asyncio.fixture
async def client(db, monkeypatch):
    """HTTP client for the API with the Kubernetes and run-launch side effects stubbed."""
    import httpx
    from fastapi import FastAPI

    import routers.runs
    import routers.settings
    import routers.sweeps
    import routers.targets
    import services.scrape_config

    async def _noop(*args, **kwargs):
        return None

    synced = []

    async def _fake_sync(targets):
        synced.append(services.scrape_config._build_scrape_yaml(targets))

    # Never start a real benchmark or talk to Kubernetes from a test.
    monkeypatch.setattr(routers.runs, "_bg_launch", _noop)
    monkeypatch.setattr(routers.sweeps, "_execute_sweep", _noop)
    monkeypatch.setattr(services.scrape_config, "_sync_scrape_secret", _fake_sync)
    services.scrape_config.reset_change_tracking()

    app = FastAPI()
    app.include_router(routers.targets.router, prefix="/api/targets")
    app.include_router(routers.runs.router, prefix="/api/runs")
    app.include_router(routers.sweeps.router, prefix="/api/sweeps")
    app.include_router(routers.settings.router, prefix="/api/settings")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.synced_scrape_yaml = synced
        yield c


class ClusterManagerStandIn:
    """Answers in place of a real cluster manager, and records every call made to it."""

    BASE = "http://10.3.0.9"

    def __init__(self):
        self.requests = []          # (method, url)
        self.fail = None            # an exception to raise for every call
        self.responses = {
            "/api/meta": {
                "cloud": "aws", "region": "us-east-1", "vpc_id": "vpc-0aaa",
                "zones": ["us-east-1a"], "project_id": "",
            },
        }

    def handler(self, request):
        import httpx

        self.requests.append((request.method, str(request.url)))
        if request.method != "GET":
            return httpx.Response(405, json={"detail": "the stand-in only allows GET"})
        if self.fail is not None:
            raise self.fail
        body = self.responses.get(request.url.path)
        if body is None:
            return httpx.Response(404, json={"detail": "Not Found"})
        if isinstance(body, httpx.Response):
            return body
        return httpx.Response(200, json=body)


@pytest.fixture
def cluster_manager(monkeypatch):
    """A stand-in cluster manager at ClusterManagerStandIn.BASE.

    The cluster manager's API can bring clusters up and down and has no login,
    so every test using this fails if anything other than a GET was sent.
    """
    import httpx

    import services.cluster_manager

    stand_in = ClusterManagerStandIn()
    monkeypatch.setattr(services.cluster_manager, "_transport", httpx.MockTransport(stand_in.handler))
    yield stand_in
    not_get = [r for r in stand_in.requests if r[0] != "GET"]
    assert not not_get, f"non-GET call(s) made to the cluster manager: {not_get}"


def cluster(bootstrap="10.0.0.1:9092", **overrides):
    """A minimal cluster config body."""
    body = {"mode": "self-hosted", "bootstrap_servers": bootstrap}
    body.update(overrides)
    return body


@pytest.fixture
def make_target(client):
    """Create a target through the API and return its JSON."""

    async def _make(name="alpha", **fields):
        body = {"name": name, "cluster": cluster()}
        body.update(fields)
        resp = await client.post("/api/targets", json=body)
        assert resp.status_code == 201, resp.text
        return resp.json()

    return _make
