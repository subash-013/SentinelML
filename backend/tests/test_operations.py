import logging
import sqlite3

import pytest
from sentinelml.auth import LoginThrottle, SessionSigner, api_key_matches, generate_api_key
from sentinelml.catalog_database import CatalogDatabase
from sentinelml.errors import ConfigurationError, DatabaseError
from sentinelml.logging_setup import STRUCTURED_LINE_PATTERN, configure_logging
from sentinelml.project_database import PROJECT_SCHEMA_VERSION_1, ProjectDatabase
from sentinelml.provisioning import provision_system
from sentinelml.secrets_store import read_or_create_secret
from sentinelml.settings import LoggingSettings


def _logging_settings(tmp_path, max_file_size_mb=1, max_backup_files=2, level="INFO"):
    return LoggingSettings(level, tmp_path / "logs", "app.log", max_file_size_mb, max_backup_files)


def test_log_lines_are_structured_and_reach_console_and_file(tmp_path, capsys, isolated_logging):
    logging_settings = _logging_settings(tmp_path)
    configure_logging(logging_settings)
    logging.getLogger("sentinelml.check").warning("disk almost full")
    logging.getLogger("sentinelml.check").critical("cannot continue")

    console_lines = capsys.readouterr().out.strip().splitlines()
    file_lines = logging_settings.file_path.read_text().strip().splitlines()
    assert console_lines == file_lines and len(file_lines) == 2
    assert all(STRUCTURED_LINE_PATTERN.match(line) for line in file_lines)
    assert "[WARN] [sentinelml.check] disk almost full" in file_lines[0]
    assert "[FATAL] [sentinelml.check] cannot continue" in file_lines[1]


def test_log_level_filters_lower_severities(tmp_path, isolated_logging):
    logging_settings = _logging_settings(tmp_path, level="ERROR")
    configure_logging(logging_settings)
    logging.getLogger("sentinelml.check").warning("hidden")
    logging.getLogger("sentinelml.check").error("shown")
    assert logging_settings.file_path.read_text().count("\n") == 1


def test_file_output_can_be_left_to_a_supervisor(tmp_path, capsys, isolated_logging):
    logging_settings = _logging_settings(tmp_path)
    configure_logging(logging_settings, write_file=False)
    logging.getLogger("sentinelml.check").info("terminal only")
    assert "terminal only" in capsys.readouterr().out
    assert not logging_settings.file_path.exists()


def test_rotation_follows_configured_size_and_backup_count(tmp_path, isolated_logging):
    logging_settings = _logging_settings(tmp_path, max_file_size_mb=1, max_backup_files=2)
    configure_logging(logging_settings)
    chunk = "x" * 100_000
    for _ in range(60):  # about 6 MB, far more than 1 MB x (1 active + 2 backups)
        logging.getLogger("sentinelml.check").info(chunk)
    log_files = sorted(path.name for path in logging_settings.directory.iterdir())
    assert log_files == ["app.log", "app.log.1", "app.log.2"]
    assert all(path.stat().st_size <= 1024 * 1024 + 200_000 for path in logging_settings.directory.iterdir())


def test_unwritable_log_directory_is_a_configuration_error(tmp_path, isolated_logging):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where a directory is needed")
    with pytest.raises(ConfigurationError, match="Cannot open log file"):
        configure_logging(LoggingSettings("INFO", blocker / "logs", "app.log", 1, 1))


def _event(event_id, prediction="no", age=40.0, version=1):
    return {"event_id": event_id, "model_version": version, "prediction_time": "2026-01-01T00:00:00+00:00",
            "producer_id": "model-server-a", "features": {"age": age}, "prediction": prediction,
            "payload_hash": f"{event_id}-{prediction}-{age}-model-server-a"}


def test_migrations_are_idempotent_and_keep_data(tmp_path):
    database = ProjectDatabase(tmp_path / "project.db")
    database.insert_events([_event("a")])
    assert database.migrate() == 4
    assert ProjectDatabase(tmp_path / "project.db").event_counts()["stored"] == 1
    with sqlite3.connect(tmp_path / "project.db") as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("PRAGMA auto_vacuum").fetchone()[0] == 2


def test_mark_all_leaves_new_critical_alerts_unviewed(tmp_path):
    database = ProjectDatabase(tmp_path / "project.db")
    database.add_activity("alert", "critical", "Earlier")
    cutoff = database.latest_critical_alert_id()
    database.add_activity("alert", "critical", "New")
    database.view_all_critical_alerts(cutoff)
    alerts = database.critical_alerts(10)
    assert next(item for item in alerts if item["title"] == "Earlier")["viewed_at"]
    assert next(item for item in alerts if item["title"] == "New")["viewed_at"] is None


def test_v1_database_migration_preserves_events_and_marks_unknown_producer(tmp_path):
    path = tmp_path / "legacy-project.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(PROJECT_SCHEMA_VERSION_1)
        connection.execute("PRAGMA user_version=1")
        connection.execute(
            "INSERT INTO events (event_id, model_version, prediction_time, received_at, features, prediction, payload_hash)"
            " VALUES ('legacy-1', 1, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00', '{}', 'no', 'legacy-hash')"
        )
        connection.execute(
            "INSERT INTO activity (created_at, kind, severity, title) VALUES"
            " ('2026-01-01T00:00:00+00:00', 'alert', 'critical', 'Old critical alert')"
        )

    database = ProjectDatabase(path)
    assert database.migrate() == 4
    assert database.event_counts()["stored"] == 1
    assert database.producer_counts()[0]["producer_id"] == "legacy"
    assert database.critical_alert_counts() == {"total": 1, "unread": 1}
    assert database.critical_alerts(1)[0]["title"] == "Old critical alert"


def test_database_without_auto_setup_demands_a_provisioned_schema(tmp_path):
    with pytest.raises(DatabaseError, match="does not exist"):
        CatalogDatabase(tmp_path / "missing.db", auto_setup=False)
    sqlite3.connect(tmp_path / "empty.db").close()
    with pytest.raises(DatabaseError, match="missing table"):
        CatalogDatabase(tmp_path / "empty.db", auto_setup=False)


def test_sqlite_failures_become_database_errors(tmp_path):
    database = CatalogDatabase(tmp_path / "catalog.db")
    with pytest.raises(DatabaseError, match="SQLite operation failed"):
        database.read_all("SELECT * FROM table_that_does_not_exist")
    with pytest.raises(ValueError, match="unknown column"):
        database.update_project(1, colour="red")


def test_event_ids_are_idempotent_and_conflicts_are_refused(tmp_path):
    database = ProjectDatabase(tmp_path / "project.db")
    first = database.insert_events([_event("a"), _event("b")])
    second = database.insert_events([_event("a"), _event("b", prediction="yes"), _event("c")])
    assert first["accepted"] == ["a", "b"]
    assert second == {"accepted": ["c"], "duplicates": ["a"], "conflicting": ["b"]}
    assert database.event_counts()["duplicate_total"] == 1
    assert {item["producer_id"]: item["stored_events"] for item in database.producer_counts()} == {"model-server-a": 3}


def test_batches_take_the_oldest_events_of_one_version_in_order(tmp_path):
    database = ProjectDatabase(tmp_path / "project.db")
    database.insert_events([_event(f"v1-{index}") for index in range(5)] + [_event("v2-0", version=2)])
    batch_number, events = database.claim_batch(1, 3)
    assert batch_number == 1 and [event["event_id"] for event in events] == ["v1-0", "v1-1", "v1-2"]
    next_number, remaining = database.claim_batch(1, 10)
    assert next_number == 2 and [event["event_id"] for event in remaining] == ["v1-3", "v1-4"]
    assert database.pending_groups() == [{"model_version": 2, "pending": 1,
                                          "oldest_received_at": database.pending_groups()[0]["oldest_received_at"]}]


def test_label_upload_sorts_every_row_into_one_outcome(tmp_path):
    database = ProjectDatabase(tmp_path / "project.db")
    database.insert_events([_event("a"), _event("b"), _event("c"), _event("d")])
    database.apply_labels([("a", "yes"), ("d", "yes")], False, "api", None, [])
    report = database.apply_labels(
        [("a", "yes"), ("d", "no"), ("b", "no"), ("b", "no"), ("zzz", "no")], False, "dashboard", "labels.csv",
        [{"event_id": "c", "label": "maybe", "problem": "label must be one of ['no', 'yes']"}],
    )
    assert {key: report[key] for key in ("matched", "replaced", "unknown_event", "duplicate", "conflicting", "invalid_label")} == \
        {"matched": 1, "replaced": 0, "unknown_event": 1, "duplicate": 2, "conflicting": 1, "invalid_label": 1}
    assert report["total_rows"] == 6
    corrected = database.apply_labels([("a", "no")], True, "dashboard", None, [])
    assert corrected["replaced"] == 1
    assert database.label_summary()["labelled"] == 3


def test_retention_deletes_expired_events_with_their_labels(tmp_path):
    database = ProjectDatabase(tmp_path / "project.db")
    database.insert_events([_event("old"), _event("new")])
    database.apply_labels([("old", "no"), ("new", "no")], False, "api", None, [])
    database.write("UPDATE events SET received_at='2000-01-01T00:00:00+00:00' WHERE event_id='old'")
    deleted = database.delete_expired("2020-01-01T00:00:00+00:00", "2000-01-01T00:00:00+00:00")
    assert deleted["events"] == 1
    assert database.event_counts()["stored"] == 1 and database.label_summary()["labelled"] == 1
    database.reclaim_space()


def test_rejection_log_keeps_only_the_most_recent_entries(tmp_path):
    database = ProjectDatabase(tmp_path / "project.db")
    database.record_rejections([(f"event-{index}", "bad") for index in range(1100)])
    assert len(database.recent_rejections(5000)) == 1000
    assert database.event_counts()["rejected_total"] == 1100


def test_provisioning_is_idempotent_and_creates_private_secrets(settings_factory, isolated_logging):
    settings = settings_factory()
    provision_system(settings)
    session_key = (settings.secrets_dir / "session_key").read_text()
    provision_system(settings)
    assert (settings.secrets_dir / "session_key").read_text() == session_key
    for secret_file in settings.secrets_dir.iterdir():
        assert oct(secret_file.stat().st_mode & 0o777) == "0o600"
    assert not (settings.data_dir / "mlflow").exists()


def test_registry_readiness_reflects_external_server_availability(platform, monkeypatch):
    worker = platform.maintenance
    worker.prepare_registry()
    assert worker.registry_ready and worker.registry_error is None
    monkeypatch.setattr(platform.registry, "is_available", lambda: False)
    worker.prepare_registry()
    assert not worker.registry_ready and "not reachable" in worker.registry_error


def test_secret_files_are_reused(tmp_path):
    assert read_or_create_secret(tmp_path, "token") == read_or_create_secret(tmp_path, "token")


def test_session_tokens_reject_tampering_and_expiry():
    signer = SessionSigner("secret", lifetime_hours=1)
    token = signer.create("admin")
    assert signer.verify(token) == "admin"
    payload, signature = token.split(".")
    assert signer.verify(payload + "." + "0" * len(signature)) is None
    assert SessionSigner("other-secret", 1).verify(token) is None
    expired = SessionSigner("secret", lifetime_hours=1)
    expired.lifetime_seconds = -1
    assert signer.verify(expired.create("admin")) is None
    assert signer.verify(None) is None and signer.verify("garbage") is None


def test_api_keys_are_stored_as_hashes():
    plain_key, key_hash, prefix = generate_api_key()
    assert plain_key not in key_hash and plain_key.startswith(prefix)
    assert api_key_matches(plain_key, key_hash) and not api_key_matches(plain_key + "x", key_hash)


def test_login_throttle_blocks_after_repeated_failures():
    throttle = LoginThrottle(max_failures=3, window_seconds=60)
    for _ in range(3):
        throttle.record_failure("10.0.0.1")
    assert throttle.is_blocked("10.0.0.1") and not throttle.is_blocked("10.0.0.2")
    throttle.reset("10.0.0.1")
    assert not throttle.is_blocked("10.0.0.1")
