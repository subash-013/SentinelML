"""FastAPI application: routers, error mapping and the platform lifecycle."""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from sentinelml.api import integration_routes, model_routes, monitoring_routes, project_routes
from sentinelml.api import system_routes
from sentinelml.auth import LoginThrottle
from sentinelml.errors import (
    AuthenticationError,
    CapacityError,
    ConflictError,
    DatabaseError,
    DataPreparationError,
    DependencyError,
    ModelArtifactError,
    NotFoundError,
    RequestValidationError,
    SentinelError,
    StorageFullError,
)
from sentinelml.platform import SentinelPlatform
from sentinelml.settings import Settings, load_settings

log = logging.getLogger("sentinelml.api")
HIGH_FREQUENCY_PATH_SUFFIXES = ("/events", "/labels")
STATUS_BY_ERROR = (
    (AuthenticationError, 401),
    (NotFoundError, 404),
    (CapacityError, 409),
    (ConflictError, 409),
    (RequestValidationError, 422),
    (DataPreparationError, 422),
    (ModelArtifactError, 422),
    (StorageFullError, 507),
    (DependencyError, 502),
    (DatabaseError, 503),
)


def create_app(settings: Optional[Settings] = None, platform: Optional[SentinelPlatform] = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        active_platform = platform or SentinelPlatform(settings)
        app.state.platform = active_platform
        active_platform.start()
        log.info("API ready: %s", settings.describe())
        yield
        active_platform.stop()

    app = FastAPI(title="SentinelML API", version="2.0.0", lifespan=lifespan)
    app.state.login_throttle = LoginThrottle()
    app.add_middleware(
        CORSMiddleware, allow_origins=list(settings.network.cors_origins), allow_credentials=True,
        allow_methods=["*"], allow_headers=["*"],
    )

    @app.middleware("http")
    async def log_changes_and_failures(request: Request, call_next):
        """Dashboard polling and the model service's frequent event/label posts would flood the log,
        so only other writes and failed requests are logged."""
        started = time.monotonic()
        response = await call_next(request)
        is_high_frequency = request.url.path.endswith(HIGH_FREQUENCY_PATH_SUFFIXES)
        if response.status_code >= 400 or (request.method != "GET" and not is_high_frequency):
            log.info("%s %s -> %d (%.0f ms)", request.method, request.url.path, response.status_code,
                     (time.monotonic() - started) * 1000)
        return response

    @app.exception_handler(SentinelError)
    async def handle_sentinel_error(request: Request, error: SentinelError) -> JSONResponse:
        status_code = next((code for error_type, code in STATUS_BY_ERROR if isinstance(error, error_type)), 500)
        log_method = log.warning if status_code < 500 or status_code == 507 else log.error
        log_method("%s %s -> %d: %s", request.method, request.url.path, status_code, error)
        return JSONResponse(status_code=status_code, content={"detail": str(error)})

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        log.error("Unhandled %s on %s %s: %s", type(error).__name__, request.method, request.url.path, error, exc_info=error)
        detail = "Internal server error; see the server log for details"
        if settings.application.environment == "development":
            detail = f"{type(error).__name__}: {error}"
        return JSONResponse(status_code=500, content={"detail": detail})

    for router in (system_routes.router, project_routes.router, monitoring_routes.router,
                   integration_routes.router, model_routes.router):
        app.include_router(router, prefix="/api")
    return app
