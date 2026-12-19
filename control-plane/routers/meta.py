"""Meta router: GET /api/meta, what this install is.

Today that is the control plane's own build: the version, commit and build time
baked into the image (Dockerfile, last stage). Nothing here calls a registry or
GitHub: there is no "update available" check.
"""
from fastapi import APIRouter

import config
from schemas import MetaOut

router = APIRouter()


@router.get("", response_model=MetaOut)
async def get_meta() -> MetaOut:
    s = config.settings
    return MetaOut(build={"version": s.omb_build_version, "commit": s.omb_build_commit, "built": s.omb_build_time})
