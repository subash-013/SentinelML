"""Unified SentinelML configuration.

Every setting lives in one KEY=VALUE file (config.env) at the repository root. The process
environment overrides the file for the backend, sandbox runner, start script and Docker Compose.
This module uses the standard
library only, so the start script can validate the configuration before anything is installed.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from sentinelml.errors import ConfigurationError

CONFIG_FILE_NAME = "config.env"
DEFAULT_BASE_DIR = Path(__file__).resolve().parents[2]

LOG_LEVELS = ("DEBUG", "INFO", "WARN", "ERROR", "FATAL")
ENVIRONMENTS = ("development", "production")
RUN_MODES = ("auto", "docker", "local")
MOUNT_MODES = ("bind", "volume")
WILDCARD_HOSTS = ("0.0.0.0", "::")
MIN_PASSWORD_LENGTH = 12

REQUIRED_KEYS = (
    "SENTINEL_ENVIRONMENT",
    "SENTINEL_RUN_MODE",
    "SENTINEL_API_HOST",
    "SENTINEL_API_PORT",
    "SENTINEL_UI_HOST",
    "SENTINEL_UI_PORT",
    "SENTINEL_DB_DIR",
    "SENTINEL_LOG_LEVEL",
    "SENTINEL_LOG_DIR",
    "SENTINEL_LOG_FILE",
    "SENTINEL_LOG_MAX_FILE_SIZE_MB",
    "SENTINEL_LOG_MAX_BACKUP_FILES",
    "SENTINEL_ADMIN_USERNAME",
    "SENTINEL_ADMIN_PASSWORD",
    "SENTINEL_MAX_PROJECTS",
    "SENTINEL_MONITORING_WORKERS",
)

# Per-project settings: (minimum, maximum, step). Shared by validation and the dashboard controls.
PROJECT_SETTING_LIMITS: Dict[str, Tuple[float, float, float]] = {
    "batch_size": (100, 5000, 50),
    "max_batch_wait_minutes": (1, 1440, 1),
    "psi_threshold": (0.05, 1.0, 0.01),
    "psi_warning_threshold": (0.01, 1.0, 0.01),
    "ks_threshold": (0.001, 0.2, 0.001),
    "chi_threshold": (0.001, 0.2, 0.001),
    "severe_feature_ratio": (0.05, 1.0, 0.05),
    "min_labels_for_performance": (200, 10000, 50),
    "performance_warning_drop": (0.005, 0.5, 0.005),
    "performance_critical_drop": (0.01, 0.5, 0.005),
    "cooldown_batches": (0, 100, 1),
    "min_improvement": (0.0, 0.5, 0.005),
}
INTEGER_PROJECT_SETTINGS = frozenset(
    {"batch_size", "max_batch_wait_minutes", "min_labels_for_performance", "cooldown_batches"}
)


@dataclass(frozen=True)
class ApplicationSettings:
    environment: str
    run_mode: str
    stack_name: str
    base_dir: Path
    data_dir: Path


@dataclass(frozen=True)
class NetworkSettings:
    api_host: str
    api_port: int
    ui_host: str
    ui_port: int
    mlflow_host: str
    mlflow_port: int
    sandbox_runner_host: str
    sandbox_runner_port: int
    api_base_url: str
    mlflow_tracking_url: str
    mlflow_public_url: str
    sandbox_runner_url: str
    cors_origins: Tuple[str, ...]


@dataclass(frozen=True)
class DatabaseSettings:
    engine: str
    directory: Path
    auto_setup: bool

    @property
    def catalog_path(self) -> Path:
        return self.directory / "catalog.db"

    def project_path(self, project_id: int) -> Path:
        return self.directory / "projects" / f"project_{project_id}.db"


@dataclass(frozen=True)
class LoggingSettings:
    level: str
    directory: Path
    file_name: str
    max_file_size_mb: int
    max_backup_files: int

    @property
    def file_path(self) -> Path:
        return self.directory / self.file_name

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024


@dataclass(frozen=True)
class SecuritySettings:
    admin_username: str
    admin_password: str
    session_hours: int
    secret_key: str
    mlflow_admin_username: str
    mlflow_admin_password: str


@dataclass(frozen=True)
class CapacitySettings:
    max_projects: int
    monitoring_workers: int
    max_events_per_request: int
    max_upload_mb: int


@dataclass(frozen=True)
class MonitoringDefaults:
    batch_size: int
    max_batch_wait_minutes: int
    min_partial_batch: int
    no_data_alert_hours: int
    psi_threshold: float
    psi_warning_threshold: float
    ks_threshold: float
    chi_threshold: float
    psi_bins: int
    min_category_share: float
    severe_feature_ratio: float
    max_reference_rows: int
    min_reference_rows: int


@dataclass(frozen=True)
class PerformanceDefaults:
    min_labels_for_performance: int
    window_events: int
    window_days: int
    performance_warning_drop: float
    performance_critical_drop: float
    critical_consecutive: int


@dataclass(frozen=True)
class RetentionSettings:
    event_days: int
    result_days: int
    project_storage_cap_mb: int
    min_free_disk_gb: float

    @property
    def project_storage_cap_bytes(self) -> int:
        return self.project_storage_cap_mb * 1024 * 1024


@dataclass(frozen=True)
class RetrainingDefaults:
    min_labelled_events: int
    max_recent_events: int
    reference_rows: int
    holdout_fraction: float
    cooldown_batches: int
    min_improvement: float


@dataclass(frozen=True)
class SandboxSettings:
    enabled: bool
    mount_mode: str
    data_volume: str
    host_data_dir: Path
    base_image: str
    cpus: float
    memory_mb: int
    train_timeout_minutes: int
    predict_timeout_minutes: int


@dataclass(frozen=True)
class Settings:
    application: ApplicationSettings
    network: NetworkSettings
    database: DatabaseSettings
    logging: LoggingSettings
    security: SecuritySettings
    capacity: CapacitySettings
    monitoring: MonitoringDefaults
    performance: PerformanceDefaults
    retention: RetentionSettings
    retraining: RetrainingDefaults
    sandbox: SandboxSettings
    mlflow_enabled: bool

    @property
    def data_dir(self) -> Path:
        return self.application.data_dir

    @property
    def secrets_dir(self) -> Path:
        return self.data_dir / "secrets"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "projects"

    @property
    def sandbox_jobs_dir(self) -> Path:
        return self.data_dir / "sandbox_jobs"

    def project_files_dir(self, project_id: int) -> Path:
        return self.uploads_dir / f"project_{project_id}"

    def default_project_settings(self) -> Dict[str, float | int | bool]:
        """Settings a new project starts with; every key can be overridden per project."""
        monitoring, performance, retraining = self.monitoring, self.performance, self.retraining
        return {
            "batch_size": monitoring.batch_size,
            "max_batch_wait_minutes": monitoring.max_batch_wait_minutes,
            "psi_threshold": monitoring.psi_threshold,
            "psi_warning_threshold": monitoring.psi_warning_threshold,
            "ks_threshold": monitoring.ks_threshold,
            "chi_threshold": monitoring.chi_threshold,
            "severe_feature_ratio": monitoring.severe_feature_ratio,
            "min_labels_for_performance": performance.min_labels_for_performance,
            "performance_warning_drop": performance.performance_warning_drop,
            "performance_critical_drop": performance.performance_critical_drop,
            "cooldown_batches": retraining.cooldown_batches,
            "min_improvement": retraining.min_improvement,
            "retraining_enabled": False,
        }

    def describe(self) -> Dict[str, str]:
        """Key settings for the startup log; secrets are never included."""
        network = self.network
        return {
            "environment": self.application.environment,
            "api": f"{network.api_host}:{network.api_port}",
            "ui": f"{network.ui_host}:{network.ui_port}",
            "mlflow": network.mlflow_tracking_url,
            "database_dir": str(self.database.directory),
            "data_dir": str(self.data_dir),
            "log_file": str(self.logging.file_path),
            "max_projects": str(self.capacity.max_projects),
            "monitoring_workers": str(self.capacity.monitoring_workers),
            "sandbox": "enabled" if self.sandbox.enabled else "disabled",
        }


def validate_project_settings(values: Mapping[str, object]) -> Tuple[Dict[str, float | int | bool], List[str]]:
    """Check per-project settings against PROJECT_SETTING_LIMITS. Returns (clean values, problems)."""
    clean: Dict[str, float | int | bool] = {}
    problems: List[str] = []
    for name, raw_value in values.items():
        if name == "retraining_enabled":
            if not isinstance(raw_value, bool):
                problems.append("retraining_enabled must be true or false")
            else:
                clean[name] = raw_value
            continue
        if name not in PROJECT_SETTING_LIMITS:
            problems.append(f"Unknown setting '{name}'")
            continue
        minimum, maximum, _ = PROJECT_SETTING_LIMITS[name]
        if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
            problems.append(f"{name} must be a number")
            continue
        if not minimum <= raw_value <= maximum:
            problems.append(f"{name}={raw_value} must be between {minimum} and {maximum}")
            continue
        clean[name] = int(raw_value) if name in INTEGER_PROJECT_SETTINGS else float(raw_value)
    return clean, problems


def check_project_settings_consistency(settings: Mapping[str, object]) -> List[str]:
    problems: List[str] = []
    if float(settings["psi_warning_threshold"]) > float(settings["psi_threshold"]):
        problems.append("psi_warning_threshold must not exceed psi_threshold")
    if float(settings["performance_warning_drop"]) > float(settings["performance_critical_drop"]):
        problems.append("performance_warning_drop must not exceed performance_critical_drop")
    return problems


# ----- parsing -----
_ASSIGNMENT = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


def _parse_value(raw_value: str) -> str:
    """Parse the right-hand side of KEY=VALUE like a shell: quotes group, ' #' starts a comment."""
    text = raw_value.strip()
    if text[:1] in ("'", '"'):
        closing = text.find(text[0], 1)
        if closing == -1:
            raise ValueError(f"unterminated quote in {raw_value.strip()!r}")
        return text[1:closing]
    return text.split(" #", 1)[0].strip()


def parse_config_file(path: Path) -> Dict[str, str]:
    """Read a KEY=VALUE configuration file; raises ConfigurationError listing every bad line."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ConfigurationError([f"Cannot read configuration file {path}: {error}"]) from error

    values: Dict[str, str] = {}
    problems: List[str] = []
    for line_number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _ASSIGNMENT.match(line)
        if match is None:
            problems.append(f"{path.name}:{line_number}: expected KEY=VALUE, found {stripped!r}")
            continue
        try:
            values[match.group(1)] = _parse_value(match.group(2))
        except ValueError as error:
            problems.append(f"{path.name}:{line_number}: {error}")
    if problems:
        raise ConfigurationError(problems)
    return values


class _SettingsReader:
    """Typed access to raw string values that records every problem instead of stopping at the first."""

    def __init__(self, values: Mapping[str, str], base_dir: Path):
        self.values = values
        self.base_dir = base_dir
        self.problems: List[str] = []

    def _raw(self, key: str) -> str:
        return self.values.get(key, "").strip()

    def text(self, key: str, default: str) -> str:
        return self._raw(key) or default

    def choice(self, key: str, default: str, options: Sequence[str]) -> str:
        value = self._raw(key) or default
        normalised = value.upper() if options[0].isupper() else value.lower()
        if normalised not in options:
            self.problems.append(f"{key}={value!r} must be one of: {', '.join(options)}")
            return default
        return normalised

    def integer(self, key: str, default: int, minimum: int, maximum: Optional[int] = None) -> int:
        raw = self._raw(key)
        if not raw:
            return default
        try:
            value = int(raw)
        except ValueError:
            self.problems.append(f"{key}={raw!r} must be a whole number")
            return default
        if value < minimum or (maximum is not None and value > maximum):
            upper = f" and at most {maximum}" if maximum is not None else ""
            self.problems.append(f"{key}={value} must be at least {minimum}{upper}")
            return default
        return value

    def number(self, key: str, default: float, minimum: float, maximum: float) -> float:
        raw = self._raw(key)
        if not raw:
            return default
        try:
            value = float(raw)
        except ValueError:
            self.problems.append(f"{key}={raw!r} must be a number")
            return default
        if not minimum <= value <= maximum:
            self.problems.append(f"{key}={value} must be between {minimum} and {maximum}")
            return default
        return value

    def boolean(self, key: str, default: bool) -> bool:
        raw = self._raw(key).lower()
        if not raw:
            return default
        if raw in ("true", "yes", "1", "on"):
            return True
        if raw in ("false", "no", "0", "off"):
            return False
        self.problems.append(f"{key}={raw!r} must be true or false")
        return default

    def host(self, key: str, default: str) -> str:
        value = self._raw(key) or default
        if re.search(r"\s", value):
            self.problems.append(f"{key}={value!r} must not contain whitespace")
            return default
        return value

    def path(self, key: str, default: str) -> Path:
        candidate = Path(self._raw(key) or default)
        return candidate if candidate.is_absolute() else self.base_dir / candidate

    def url(self, key: str, default: str) -> str:
        value = self._raw(key).rstrip("/")
        if not value:
            return default
        if not re.match(r"^https?://[^\s/]+", value):
            self.problems.append(f"{key}={value!r} must start with http:// or https://")
            return default
        return value

    def password(self, key: str, default: str) -> str:
        value = self._raw(key) or default
        if len(value) < MIN_PASSWORD_LENGTH:
            self.problems.append(f"{key} must be at least {MIN_PASSWORD_LENGTH} characters long")
        return value

    def name(self, key: str, default: str) -> str:
        value = self._raw(key) or default
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,62}", value):
            self.problems.append(f"{key}={value!r} must use lowercase letters, digits, '.', '_' or '-'")
            return default
        return value


def _locate_config_file(environment: Mapping[str, str], base_dir: Path) -> Optional[Path]:
    explicit = environment.get("SENTINEL_CONFIG_FILE")
    if explicit:
        return Path(explicit)
    default = base_dir / CONFIG_FILE_NAME
    return default if default.is_file() else None


def _local_url(host: str, port: int) -> str:
    reachable_host = "127.0.0.1" if host in WILDCARD_HOSTS else host
    return f"http://{reachable_host}:{port}"


def load_settings(
    environ: Optional[Mapping[str, str]] = None,
    config_file: Optional[Path] = None,
    require_complete: bool = False,
) -> Settings:
    """Build validated settings from config.env and the environment (the environment wins).

    When `environ` is given (tests) the configuration file is only read if `config_file` is also given.
    With `require_complete` every key in REQUIRED_KEYS must be present, as enforced by start.sh.
    """
    process_environment = dict(os.environ if environ is None else environ)
    base_dir = Path(process_environment.get("SENTINEL_BASE_DIR") or DEFAULT_BASE_DIR)
    if config_file is None and environ is None:
        config_file = _locate_config_file(process_environment, base_dir)
    file_values = parse_config_file(config_file) if config_file else {}
    values = {**file_values, **{key: value for key, value in process_environment.items() if key.startswith("SENTINEL_")}}

    reader = _SettingsReader(values, base_dir)
    if require_complete:
        for key in REQUIRED_KEYS:
            if not values.get(key, "").strip():
                reader.problems.append(f"{key} is required but missing or empty")

    settings = _build_settings(reader, base_dir)
    if reader.problems:
        raise ConfigurationError(reader.problems)
    return settings


def _build_network(reader: _SettingsReader) -> NetworkSettings:
    api_host = reader.host("SENTINEL_API_HOST", "127.0.0.1")
    api_port = reader.integer("SENTINEL_API_PORT", 9902, 1, 65535)
    ui_host = reader.host("SENTINEL_UI_HOST", "127.0.0.1")
    ui_port = reader.integer("SENTINEL_UI_PORT", 9901, 1, 65535)
    mlflow_host = reader.host("SENTINEL_MLFLOW_HOST", "127.0.0.1")
    mlflow_port = reader.integer("SENTINEL_MLFLOW_PORT", 9903, 1, 65535)
    sandbox_runner_port = reader.integer("SENTINEL_SANDBOX_RUNNER_PORT", 9905, 1, 65535)

    ports = {
        "SENTINEL_API_PORT": api_port, "SENTINEL_UI_PORT": ui_port,
        "SENTINEL_SANDBOX_RUNNER_PORT": sandbox_runner_port,
    }
    seen_ports: Dict[int, str] = {}
    for key, port in ports.items():
        if port in seen_ports:
            reader.problems.append(f"{key} and {seen_ports[port]} must differ (both are {port})")
        seen_ports.setdefault(port, key)

    public_mlflow_host = "localhost" if mlflow_host in WILDCARD_HOSTS else mlflow_host
    configured_origins = [
        origin.strip().rstrip("/") for origin in reader.text("SENTINEL_CORS_ORIGINS", "").split(",") if origin.strip()
    ]
    return NetworkSettings(
        api_host=api_host,
        api_port=api_port,
        ui_host=ui_host,
        ui_port=ui_port,
        mlflow_host=mlflow_host,
        mlflow_port=mlflow_port,
        sandbox_runner_host=reader.host("SENTINEL_SANDBOX_RUNNER_HOST", "127.0.0.1"),
        sandbox_runner_port=sandbox_runner_port,
        api_base_url=reader.url("SENTINEL_API_BASE_URL", _local_url(api_host, api_port)),
        mlflow_tracking_url=reader.url("SENTINEL_MLFLOW_TRACKING_URL", _local_url(mlflow_host, mlflow_port)),
        mlflow_public_url=reader.url("SENTINEL_MLFLOW_PUBLIC_URL", f"http://{public_mlflow_host}:{mlflow_port}"),
        sandbox_runner_url=reader.url("SENTINEL_SANDBOX_RUNNER_URL", f"http://127.0.0.1:{sandbox_runner_port}"),
        cors_origins=tuple(configured_origins) or (f"http://localhost:{ui_port}", f"http://127.0.0.1:{ui_port}"),
    )


def _build_settings(reader: _SettingsReader, base_dir: Path) -> Settings:
    data_dir = reader.path("SENTINEL_DATA_DIR", "data")
    stack_name = reader.name("SENTINEL_STACK_NAME", "sentinelml")
    monitoring = MonitoringDefaults(
        batch_size=reader.integer("SENTINEL_BATCH_SIZE", 500, 100, 5000),
        max_batch_wait_minutes=reader.integer("SENTINEL_MAX_BATCH_WAIT_MINUTES", 60, 1, 1440),
        min_partial_batch=reader.integer("SENTINEL_MIN_PARTIAL_BATCH", 100, 50, 5000),
        no_data_alert_hours=reader.integer("SENTINEL_NO_DATA_ALERT_HOURS", 24, 1, 168),
        psi_threshold=reader.number("SENTINEL_PSI_THRESHOLD", 0.2, 0.05, 1.0),
        psi_warning_threshold=reader.number("SENTINEL_PSI_WARNING_THRESHOLD", 0.1, 0.01, 1.0),
        ks_threshold=reader.number("SENTINEL_KS_P_VALUE_THRESHOLD", 0.05, 0.001, 0.2),
        chi_threshold=reader.number("SENTINEL_CHI_P_VALUE_THRESHOLD", 0.05, 0.001, 0.2),
        psi_bins=reader.integer("SENTINEL_PSI_BINS", 10, 2, 100),
        min_category_share=reader.number("SENTINEL_MIN_CATEGORY_SHARE", 0.02, 0.0, 0.5),
        severe_feature_ratio=reader.number("SENTINEL_SEVERE_FEATURE_RATIO", 0.2, 0.05, 1.0),
        max_reference_rows=reader.integer("SENTINEL_MAX_REFERENCE_ROWS", 20000, 1000),
        min_reference_rows=reader.integer("SENTINEL_MIN_REFERENCE_ROWS", 1000, 100),
    )
    if monitoring.psi_warning_threshold > monitoring.psi_threshold:
        reader.problems.append("SENTINEL_PSI_WARNING_THRESHOLD must not exceed SENTINEL_PSI_THRESHOLD")
    performance = PerformanceDefaults(
        min_labels_for_performance=reader.integer("SENTINEL_MIN_LABELS_FOR_PERFORMANCE", 500, 200, 10000),
        window_events=reader.integer("SENTINEL_PERFORMANCE_WINDOW_EVENTS", 5000, 200, 100000),
        window_days=reader.integer("SENTINEL_PERFORMANCE_WINDOW_DAYS", 30, 1, 365),
        performance_warning_drop=reader.number("SENTINEL_PERFORMANCE_WARNING_DROP", 0.03, 0.005, 0.5),
        performance_critical_drop=reader.number("SENTINEL_PERFORMANCE_CRITICAL_DROP", 0.05, 0.01, 0.5),
        critical_consecutive=reader.integer("SENTINEL_PERFORMANCE_CRITICAL_CONSECUTIVE", 2, 1, 10),
    )
    if performance.performance_warning_drop > performance.performance_critical_drop:
        reader.problems.append("SENTINEL_PERFORMANCE_WARNING_DROP must not exceed SENTINEL_PERFORMANCE_CRITICAL_DROP")
    sandbox_host_data_dir = reader.path("SENTINEL_SANDBOX_HOST_DATA_DIR", str(data_dir))

    return Settings(
        application=ApplicationSettings(
            environment=reader.choice("SENTINEL_ENVIRONMENT", "production", ENVIRONMENTS),
            run_mode=reader.choice("SENTINEL_RUN_MODE", "auto", RUN_MODES),
            stack_name=stack_name,
            base_dir=base_dir,
            data_dir=data_dir,
        ),
        network=_build_network(reader),
        database=DatabaseSettings(
            engine=reader.choice("SENTINEL_DB_ENGINE", "sqlite", ("sqlite",)),
            directory=reader.path("SENTINEL_DB_DIR", "data/db"),
            auto_setup=reader.boolean("SENTINEL_DB_AUTO_SETUP", True),
        ),
        logging=LoggingSettings(
            level=reader.choice("SENTINEL_LOG_LEVEL", "INFO", LOG_LEVELS),
            directory=reader.path("SENTINEL_LOG_DIR", "logs"),
            file_name=_log_file_name(reader),
            max_file_size_mb=reader.integer("SENTINEL_LOG_MAX_FILE_SIZE_MB", 10, 1),
            max_backup_files=reader.integer("SENTINEL_LOG_MAX_BACKUP_FILES", 5, 1),
        ),
        security=SecuritySettings(
            admin_username=reader.name("SENTINEL_ADMIN_USERNAME", "admin"),
            admin_password=reader.password("SENTINEL_ADMIN_PASSWORD", "sentinel-admin-password"),
            session_hours=reader.integer("SENTINEL_SESSION_HOURS", 12, 1, 720),
            secret_key=reader.text("SENTINEL_SECRET_KEY", ""),
            mlflow_admin_username=reader.name("SENTINEL_MLFLOW_ADMIN_USERNAME", "sentinel-admin"),
            mlflow_admin_password=reader.password("SENTINEL_MLFLOW_ADMIN_PASSWORD", "sentinel-mlflow-admin-password"),
        ),
        capacity=CapacitySettings(
            max_projects=reader.integer("SENTINEL_MAX_PROJECTS", 5, 1, 50),
            monitoring_workers=reader.integer("SENTINEL_MONITORING_WORKERS", 5, 1, 32),
            max_events_per_request=reader.integer("SENTINEL_MAX_EVENTS_PER_REQUEST", 1000, 1, 10000),
            max_upload_mb=reader.integer("SENTINEL_MAX_UPLOAD_MB", 500, 1, 10000),
        ),
        monitoring=monitoring,
        performance=performance,
        retention=RetentionSettings(
            event_days=reader.integer("SENTINEL_EVENT_RETENTION_DAYS", 30, 1, 3650),
            result_days=reader.integer("SENTINEL_RESULT_RETENTION_DAYS", 365, 1, 3650),
            project_storage_cap_mb=reader.integer("SENTINEL_PROJECT_STORAGE_CAP_MB", 2048, 10, 1_000_000),
            min_free_disk_gb=reader.number("SENTINEL_MIN_FREE_DISK_GB", 10.0, 0.0, 100_000.0),
        ),
        retraining=RetrainingDefaults(
            min_labelled_events=reader.integer("SENTINEL_RETRAIN_MIN_LABELLED_EVENTS", 1000, 100, 1_000_000),
            max_recent_events=reader.integer("SENTINEL_RETRAIN_MAX_RECENT_EVENTS", 5000, 100, 1_000_000),
            reference_rows=reader.integer("SENTINEL_RETRAIN_REFERENCE_ROWS", 8000, 0, 1_000_000),
            holdout_fraction=reader.number("SENTINEL_RETRAIN_HOLDOUT_FRACTION", 0.3, 0.1, 0.5),
            cooldown_batches=reader.integer("SENTINEL_RETRAIN_COOLDOWN_BATCHES", 3, 0, 100),
            min_improvement=reader.number("SENTINEL_MIN_IMPROVEMENT", 0.01, 0.0, 0.5),
        ),
        sandbox=SandboxSettings(
            enabled=reader.boolean("SENTINEL_SANDBOX_ENABLED", True),
            mount_mode=reader.choice("SENTINEL_SANDBOX_MOUNT_MODE", "bind", MOUNT_MODES),
            data_volume=reader.text("SENTINEL_SANDBOX_DATA_VOLUME", f"{stack_name}-data"),
            host_data_dir=sandbox_host_data_dir,
            base_image=reader.text("SENTINEL_SANDBOX_BASE_IMAGE", f"{stack_name}-sandbox-base:latest"),
            cpus=reader.number("SENTINEL_SANDBOX_CPUS", 2.0, 0.25, 64.0),
            memory_mb=reader.integer("SENTINEL_SANDBOX_MEMORY_MB", 4096, 256, 262144),
            train_timeout_minutes=reader.integer("SENTINEL_SANDBOX_TRAIN_TIMEOUT_MINUTES", 60, 1, 1440),
            predict_timeout_minutes=reader.integer("SENTINEL_SANDBOX_PREDICT_TIMEOUT_MINUTES", 10, 1, 1440),
        ),
        mlflow_enabled=reader.boolean("SENTINEL_MLFLOW_ENABLED", False),
    )


def _log_file_name(reader: _SettingsReader) -> str:
    file_name = reader.text("SENTINEL_LOG_FILE", "sentinelml.log")
    if Path(file_name).name != file_name:
        reader.problems.append(f"SENTINEL_LOG_FILE={file_name!r} must be a file name, not a path (use SENTINEL_LOG_DIR for the folder)")
        return "sentinelml.log"
    return file_name
