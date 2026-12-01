import pytest
from sentinelml.errors import ConfigurationError
from sentinelml.settings import (
    REQUIRED_KEYS,
    check_project_settings_consistency,
    load_settings,
    parse_config_file,
    validate_project_settings,
)

COMPLETE_VALUES = {
    "SENTINEL_ENVIRONMENT": "production",
    "SENTINEL_RUN_MODE": "auto",
    "SENTINEL_API_HOST": "127.0.0.1",
    "SENTINEL_API_PORT": "8765",
    "SENTINEL_UI_HOST": "127.0.0.1",
    "SENTINEL_UI_PORT": "5173",
    "SENTINEL_DB_DIR": "data/db",
    "SENTINEL_LOG_LEVEL": "INFO",
    "SENTINEL_LOG_DIR": "logs",
    "SENTINEL_LOG_FILE": "sentinelml.log",
    "SENTINEL_LOG_MAX_FILE_SIZE_MB": "10",
    "SENTINEL_LOG_MAX_BACKUP_FILES": "5",
    "SENTINEL_ADMIN_USERNAME": "admin",
    "SENTINEL_ADMIN_PASSWORD": "a-long-enough-password",
    "SENTINEL_MAX_PROJECTS": "5",
    "SENTINEL_MONITORING_WORKERS": "5",
}


def test_defaults_follow_the_design_decisions():
    settings = load_settings(environ={})
    assert settings.capacity.max_projects == 5 and settings.capacity.monitoring_workers == 5
    assert settings.monitoring.batch_size == 500 and settings.monitoring.max_batch_wait_minutes == 60
    assert settings.monitoring.min_partial_batch == 100 and settings.monitoring.no_data_alert_hours == 24
    assert settings.performance.min_labels_for_performance == 500
    assert (settings.performance.performance_warning_drop, settings.performance.performance_critical_drop) == (0.03, 0.05)
    assert settings.performance.critical_consecutive == 2
    assert settings.retention.event_days == 30 and settings.retention.project_storage_cap_mb == 2048
    assert settings.default_project_settings()["retraining_enabled"] is False


def test_internal_urls_follow_the_configured_ports():
    settings = load_settings(environ={"SENTINEL_MLFLOW_HOST": "0.0.0.0", "SENTINEL_MLFLOW_PORT": "7000"})
    assert settings.network.mlflow_tracking_url == "http://127.0.0.1:7000"
    assert settings.network.mlflow_public_url == "http://localhost:7000"


def test_required_keys_are_all_present_in_the_complete_fixture():
    assert set(COMPLETE_VALUES) == set(REQUIRED_KEYS)
    assert load_settings(environ=COMPLETE_VALUES, require_complete=True)


def test_missing_required_keys_are_all_reported():
    with pytest.raises(ConfigurationError) as raised:
        load_settings(environ={"SENTINEL_API_PORT": "9000"}, require_complete=True)
    assert "SENTINEL_UI_PORT is required" in str(raised.value)
    assert "SENTINEL_ADMIN_PASSWORD is required" in str(raised.value)
    assert "SENTINEL_API_PORT is required" not in str(raised.value)


def test_every_invalid_value_is_reported_together():
    with pytest.raises(ConfigurationError) as raised:
        load_settings(environ={
            "SENTINEL_API_PORT": "99999",
            "SENTINEL_UI_PORT": "abc",
            "SENTINEL_LOG_LEVEL": "LOUD",
            "SENTINEL_BATCH_SIZE": "20",
            "SENTINEL_ADMIN_PASSWORD": "short",
            "SENTINEL_SANDBOX_MOUNT_MODE": "nfs",
        })
    problems = raised.value.problems
    assert len(problems) == 6
    assert any("SENTINEL_ADMIN_PASSWORD" in problem and "12 characters" in problem for problem in problems)


def test_all_service_ports_must_differ():
    with pytest.raises(ConfigurationError, match="SENTINEL_SANDBOX_RUNNER_PORT and SENTINEL_API_PORT must differ"):
        load_settings(environ={"SENTINEL_API_PORT": "9000", "SENTINEL_SANDBOX_RUNNER_PORT": "9000"})


def test_warning_thresholds_must_not_exceed_critical_ones():
    with pytest.raises(ConfigurationError, match="SENTINEL_PERFORMANCE_WARNING_DROP"):
        load_settings(environ={"SENTINEL_PERFORMANCE_WARNING_DROP": "0.2", "SENTINEL_PERFORMANCE_CRITICAL_DROP": "0.1"})


def test_project_settings_are_checked_against_limits():
    clean, problems = validate_project_settings({"batch_size": 700, "psi_threshold": 5, "colour": "red",
                                                 "retraining_enabled": "yes", "cooldown_batches": 2.0})
    assert clean == {"batch_size": 700, "cooldown_batches": 2}
    assert len(problems) == 3
    defaults = load_settings(environ={}).default_project_settings()
    assert check_project_settings_consistency({**defaults, "psi_warning_threshold": 0.5}) == [
        "psi_warning_threshold must not exceed psi_threshold"]


def test_config_file_is_parsed_and_environment_wins(tmp_path):
    config_file = tmp_path / "config.env"
    config_file.write_text(
        "# comment line\n"
        "SENTINEL_API_PORT=9100   # inline comment\n"
        'SENTINEL_MLFLOW_TRACKING_URL="https://example.test/abc#fragment"\n'
        "\n"
        "SENTINEL_UI_PORT=9101\n"
    )
    assert parse_config_file(config_file)["SENTINEL_MLFLOW_TRACKING_URL"] == "https://example.test/abc#fragment"
    from_file = load_settings(environ={}, config_file=config_file)
    assert from_file.network.api_port == 9100 and from_file.network.mlflow_tracking_url == "https://example.test/abc#fragment"
    overridden = load_settings(environ={"SENTINEL_API_PORT": "9200"}, config_file=config_file)
    assert overridden.network.api_port == 9200 and overridden.network.ui_port == 9101


def test_malformed_config_lines_are_reported_with_line_numbers(tmp_path):
    config_file = tmp_path / "config.env"
    config_file.write_text("SENTINEL_API_PORT=9100\nthis is not an assignment\nSENTINEL_UI_HOST='unterminated\n")
    with pytest.raises(ConfigurationError) as raised:
        parse_config_file(config_file)
    assert "config.env:2" in str(raised.value) and "config.env:3" in str(raised.value)


def test_relative_paths_resolve_against_the_base_directory(tmp_path):
    settings = load_settings(environ={"SENTINEL_BASE_DIR": str(tmp_path), "SENTINEL_LOG_DIR": "var/logs"})
    assert settings.logging.directory == tmp_path / "var" / "logs"
    assert settings.database.catalog_path == tmp_path / "data" / "db" / "catalog.db"
    assert settings.database.project_path(3) == tmp_path / "data" / "db" / "projects" / "project_3.db"


def test_example_config_passes_the_start_script_check(monkeypatch, tmp_path, isolated_logging):
    from sentinelml.__main__ import main
    from sentinelml.settings import DEFAULT_BASE_DIR

    monkeypatch.setenv("SENTINEL_CONFIG_FILE", str(DEFAULT_BASE_DIR / "config.env.example"))
    monkeypatch.setenv("SENTINEL_ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("SENTINEL_LOG_DIR", str(tmp_path / "logs"))
    assert main(["check-config"]) == 0


def test_check_config_command_fails_with_exit_code_2_and_names_the_problem(monkeypatch, capsys):
    from sentinelml.__main__ import main
    from sentinelml.settings import DEFAULT_BASE_DIR

    monkeypatch.setenv("SENTINEL_CONFIG_FILE", str(DEFAULT_BASE_DIR / "config.env.example"))
    monkeypatch.setenv("SENTINEL_ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("SENTINEL_API_PORT", "abc")
    assert main(["check-config"]) == 2
    assert "[FATAL]" in capsys.readouterr().err
