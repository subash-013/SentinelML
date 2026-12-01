"""Model version decisions: approve or decline a candidate, roll back to an earlier version."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends

from sentinelml.api.dependencies import get_platform, project_for_user, require_user
from sentinelml.platform import SentinelPlatform

router = APIRouter(prefix="/projects/{project_id}/models/{version}")


@router.post("/approve")
def approve(version: int, project: Dict[str, Any] = Depends(project_for_user), username: str = Depends(require_user),
            platform: SentinelPlatform = Depends(get_platform)):
    return platform.lifecycle.approve(project, version, username)


@router.post("/decline")
def decline(version: int, project: Dict[str, Any] = Depends(project_for_user), username: str = Depends(require_user),
            platform: SentinelPlatform = Depends(get_platform)):
    return platform.lifecycle.decline(project, version, username)


@router.post("/rollback")
def rollback(version: int, project: Dict[str, Any] = Depends(project_for_user), username: str = Depends(require_user),
             platform: SentinelPlatform = Depends(get_platform)):
    return platform.lifecycle.rollback(project, version, username)
