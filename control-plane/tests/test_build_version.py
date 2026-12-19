"""Which version of the control plane is running.

The image carries its version, commit and build time, set at build time by the
publish workflow or `make image`; GET /api/meta returns them. This checks the
endpoint, the workflow's tag step (run in bash with docker replaced) and
`make image` (with docker replaced).
"""
import os
import shutil
import stat
import subprocess
from pathlib import Path

import httpx
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/build-control-plane.yml"
SHA = "689fbf7d1c2e3f4a5b6c7d8e9f0a1b2c3d4e5f60"
IMAGE = "ghcr.io/acme/omb-control-plane"

needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


# --- the endpoint ---------------------------------------------------------------


async def get_meta():
    from fastapi import FastAPI

    import routers.meta

    app = FastAPI()
    app.include_router(routers.meta.router, prefix="/api/meta")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.get("/api/meta")
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_meta_returns_the_build_values_from_the_environment(monkeypatch):
    import config

    monkeypatch.setenv("OMB_BUILD_VERSION", "0.1.0+689fbf7")
    monkeypatch.setenv("OMB_BUILD_COMMIT", SHA)
    monkeypatch.setenv("OMB_BUILD_TIME", "2026-12-18T23:59:14Z")
    monkeypatch.setattr(config, "settings", config.Settings())

    body = await get_meta()

    assert body["build"] == {"version": "0.1.0+689fbf7", "commit": SHA, "built": "2026-12-18T23:59:14Z"}


@pytest.mark.asyncio
async def test_meta_says_dev_when_nothing_was_built_in(monkeypatch):
    import config

    for name in ("OMB_BUILD_VERSION", "OMB_BUILD_COMMIT", "OMB_BUILD_TIME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config, "settings", config.Settings())

    body = await get_meta()

    assert body["build"] == {"version": "dev", "commit": "", "built": ""}


def test_the_dockerfile_builds_the_version_in_last_with_oci_labels():
    text = (ROOT / "control-plane/Dockerfile").read_text()
    final = text[text.rindex("\nFROM "):]
    tail = final[final.index("ARG OMB_BUILD_VERSION"):]

    assert "ARG OMB_BUILD_VERSION=dev" in tail
    assert "ARG OMB_BUILD_COMMIT=\n" in tail and "ARG OMB_BUILD_TIME=\n" in tail
    for label, arg in (("version", "VERSION"), ("revision", "COMMIT"), ("created", "TIME")):
        assert f'org.opencontainers.image.{label}="${{OMB_BUILD_{arg}}}"' in tail
    # Only the start command follows, so a new commit rebuilds only this layer.
    after = [line for line in tail.splitlines() if line.startswith(("COPY", "RUN", "ADD"))]
    assert after == []


# --- the publish workflow's tag step -------------------------------------------


_DOCKER = r'''#!/bin/bash
# Stand-in docker: `buildx imagetools inspect IMAGE:TAG` succeeds only for tags listed in $FAKE_PUBLISHED.
echo "$*" >> "$FAKE_DOCKER_LOG"
if [ "$1 $2 $3" = "buildx imagetools inspect" ]; then
  tag="${4##*:}"
  for t in $FAKE_PUBLISHED; do [ "$t" = "$tag" ] && exit 0; done
  exit 1
fi
exit 0
'''


def _tag_step():
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    steps = jobs["build"]["steps"]
    return next(s for s in steps if s.get("id") == "tags")


def _fake_bin(tmp_path, name, body):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    path = bin_dir / name
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return bin_dir


def run_tag_step(tmp_path, ref, published=""):
    step = _tag_step()
    assert "${{" not in step["run"], "the script must read its inputs from env, so it can run outside Actions"
    work = tmp_path / "repo"
    work.mkdir()
    (work / "VERSION").write_text("0.1.0\n")
    out = tmp_path / "github_output"
    out.write_text("")
    bin_dir = _fake_bin(tmp_path, "docker", _DOCKER)
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "IMAGE": IMAGE, "SHA": SHA, "REF": ref,
        "GITHUB_OUTPUT": str(out),
        "FAKE_PUBLISHED": published, "FAKE_DOCKER_LOG": str(tmp_path / "docker.log"),
    }
    for key in step.get("env", {}):
        assert key in env, f"the tag step reads {key}, which this test does not set"
    result = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=work, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr + result.stdout
    outputs = dict(line.split("=", 1) for line in out.read_text().splitlines() if "=" in line)
    outputs["tags"] = set(outputs["tags"].split(","))
    return outputs, result.stdout


@needs_bash
def test_main_with_an_unpublished_version_is_the_release(tmp_path):
    outputs, _ = run_tag_step(tmp_path, "refs/heads/main", published="")

    assert outputs["version"] == "0.1.0"
    assert outputs["tags"] == {f"{IMAGE}:{SHA}", f"{IMAGE}:latest", f"{IMAGE}:0.1.0"}
    assert outputs["built"].endswith("Z") and "T" in outputs["built"]


@needs_bash
def test_main_with_a_published_version_is_not_a_release(tmp_path):
    outputs, stdout = run_tag_step(tmp_path, "refs/heads/main", published="0.1.0 latest")

    assert outputs["version"] == "0.1.0+689fbf7"
    assert outputs["tags"] == {f"{IMAGE}:{SHA}", f"{IMAGE}:latest"}
    assert "already published" in stdout


@needs_bash
def test_a_branch_build_is_never_a_release(tmp_path):
    outputs, _ = run_tag_step(tmp_path, "refs/heads/feat/thing", published="")

    assert outputs["version"] == "0.1.0+689fbf7"
    assert outputs["tags"] == {f"{IMAGE}:{SHA}"}


def test_the_build_step_passes_the_chosen_values_as_build_args():
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["build"]["steps"]
    build = next(s for s in steps if "build-push-action" in s.get("uses", ""))
    args = build["with"]["build-args"]

    assert build["with"]["tags"] == "${{ steps.tags.outputs.tags }}"
    assert "OMB_BUILD_VERSION=${{ steps.tags.outputs.version }}" in args
    assert "OMB_BUILD_COMMIT=${{ github.sha }}" in args
    assert "OMB_BUILD_TIME=${{ steps.tags.outputs.built }}" in args


def test_changing_only_the_version_file_publishes():
    on = yaml.safe_load(WORKFLOW.read_text())[True]  # PyYAML reads the key "on" as True
    assert "VERSION" in on["push"]["paths"]


# --- make image ------------------------------------------------------------------


_DOCKER_BUILD = r'''#!/bin/bash
printf '%s\n' "$@" > "$FAKE_DOCKER_ARGS"
'''


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})


def make_image(tmp_path, change=None):
    """Run `make image` in a throwaway copy of the repo, with docker replaced."""
    repo = tmp_path / "repo"
    (repo / "control-plane").mkdir(parents=True)
    shutil.copy(ROOT / "Makefile", repo / "Makefile")
    (repo / "VERSION").write_text("0.1.0\n")
    (repo / "control-plane" / "Dockerfile").write_text("FROM scratch\n")
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "init")
    if change:
        change(repo)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    bin_dir = _fake_bin(tmp_path, "docker", _DOCKER_BUILD)
    args_file = tmp_path / "docker-args"
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_DOCKER_ARGS": str(args_file)}
    result = subprocess.run(["make", "-s", "image"], cwd=repo, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr + result.stdout
    args = args_file.read_text().splitlines()
    build_args = dict(a.split("=", 1) for prev, a in zip(args, args[1:]) if prev == "--build-arg")
    return build_args, head, args


pytestmark_make = pytest.mark.skipif(shutil.which("make") is None or shutil.which("git") is None,
                                     reason="needs make and git")


@needs_bash
@pytestmark_make
def test_make_image_labels_a_clean_build_as_local(tmp_path):
    build_args, head, args = make_image(tmp_path)

    assert build_args["OMB_BUILD_VERSION"] == f"0.1.0+{head[:7]}.local"
    assert build_args["OMB_BUILD_COMMIT"] == head
    assert build_args["OMB_BUILD_TIME"].endswith("Z")
    assert args[0] == "build"


@needs_bash
@pytestmark_make
def test_make_image_adds_dirty_for_uncommitted_changes_to_tracked_files(tmp_path):
    build_args, head, _ = make_image(tmp_path, change=lambda repo: (repo / "VERSION").write_text("0.1.0\n\n"))

    assert build_args["OMB_BUILD_VERSION"] == f"0.1.0+{head[:7]}.local.dirty"


@needs_bash
@pytestmark_make
def test_make_image_ignores_untracked_files(tmp_path):
    build_args, head, _ = make_image(tmp_path, change=lambda repo: (repo / "notes.txt").write_text("x"))

    assert build_args["OMB_BUILD_VERSION"] == f"0.1.0+{head[:7]}.local"
