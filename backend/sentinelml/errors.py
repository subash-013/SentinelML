"""Exceptions raised by SentinelML. Each carries the context needed to fix the problem."""
from __future__ import annotations

from typing import List


class SentinelError(Exception):
    """Base class for all expected SentinelML failures."""


class ConfigurationError(SentinelError):
    """The configuration file or environment is missing, malformed or out of range."""

    def __init__(self, problems: List[str]):
        self.problems = problems
        super().__init__("Invalid configuration:\n  - " + "\n  - ".join(problems))


class DatabaseError(SentinelError):
    """A SQLite operation failed or the schema is not provisioned."""


class DataPreparationError(SentinelError):
    """Raw data could not be downloaded, parsed or transformed."""


class ModelArtifactError(SentinelError):
    """A model file could not be read from or written to disk."""


class RequestValidationError(SentinelError):
    """A request carried invalid input (bad file, field or value). Maps to HTTP 422."""


class NotFoundError(SentinelError):
    """The requested project, batch, model version or job does not exist. Maps to HTTP 404."""


class ConflictError(SentinelError):
    """The request conflicts with the current state (for example a paused or archived project). Maps to HTTP 409."""


class CapacityError(SentinelError):
    """An instance-wide limit, such as the maximum number of projects, is reached. Maps to HTTP 409."""


class StorageFullError(SentinelError):
    """A project's storage cap is reached; new events are refused, never dropped silently. Maps to HTTP 507."""


class AuthenticationError(SentinelError):
    """Missing or invalid credentials (dashboard session or project API key). Maps to HTTP 401."""


class DependencyError(SentinelError):
    """A service SentinelML depends on failed or is unreachable. Maps to HTTP 502."""


class SandboxError(DependencyError):
    """The sandbox runner or a sandbox job failed."""


class RegistryError(DependencyError):
    """An MLflow tracking or model registry operation failed."""
