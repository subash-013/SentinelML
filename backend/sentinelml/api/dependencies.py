"""Request dependencies: the platform, dashboard sessions and project API keys."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import Depends, Header, Request

from sentinelml.auth import SESSION_COOKIE_NAME, api_key_matches
from sentinelml.errors import AuthenticationError
from sentinelml.platform import SentinelPlatform


def get_platform(request: Request) -> SentinelPlatform:
    return request.app.state.platform


def session_user(request: Request) -> Optional[str]:
    return get_platform(request).sessions.verify(request.cookies.get(SESSION_COOKIE_NAME))


def require_user(request: Request) -> str:
    username = session_user(request)
    if username is None:
        raise AuthenticationError("Sign in to the dashboard first")
    return username


def _presented_api_key(x_api_key: Optional[str], authorization: Optional[str]) -> Optional[str]:
    if x_api_key:
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def project_for_api_key(
    project_id: int,
    platform: SentinelPlatform = Depends(get_platform),
    x_api_key: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    """The project, when the request carries that project's API key."""
    project = platform.project(project_id)
    if not api_key_matches(_presented_api_key(x_api_key, authorization), project["api_key_hash"]):
        raise AuthenticationError("Missing or invalid project API key (send it in the X-API-Key header)")
    return project


def project_for_user_or_api_key(
    project_id: int,
    request: Request,
    platform: SentinelPlatform = Depends(get_platform),
    x_api_key: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    project = platform.project(project_id)
    if session_user(request) is not None:
        return project
    if api_key_matches(_presented_api_key(x_api_key, authorization), project["api_key_hash"]):
        return project
    raise AuthenticationError("Sign in to the dashboard or send the project API key in the X-API-Key header")


def project_for_user(
    project_id: int, platform: SentinelPlatform = Depends(get_platform), username: str = Depends(require_user)
) -> Dict[str, Any]:
    return platform.project(project_id)
