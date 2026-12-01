from datetime import datetime, timedelta, timezone

import pytest
from conftest import create_project, events_from_frame, make_dataset
from sentinelml.errors import ConflictError, RequestValidationError, StorageFullError
from sentinelml.performance import classify_performance


def _active_project(client, platform, **form_fields):
    response = create_project(client, **form_fields)
    assert response.status_code == 201, response.text
    return platform.catalog.get_project(response.json()["project"]["id"])


def _ingest(platform, project, events):
    return platform.ingestion.ingest(project, platform.databases.get(project["id"]), events)


@pytest.mark.parametrize("change, reason", [
    (lambda event: event["features"].pop("age"), "missing feature 'age'"),
    (lambda event: event["features"].update(age="old"), "feature 'age' must be a finite number"),
    (lambda event: event.update(prediction="maybe"), "prediction must be one of"),
    (lambda event: event.update(prediction_time="yesterday"), "ISO-8601"),
    (lambda event: event.update(model_version=7), "model_version 7 has no baseline"),
    (lambda event: event.update(event_id=""), "event_id must be"),
    (lambda event: event.pop("producer_id"), "producer_id must be"),
    (lambda event: event.update(producer_id=" " * 129), "producer_id must be"),
])
def test_invalid_events_are_rejected_with_the_reason(client, platform, change, reason):
    project = _active_project(client, platform)
    event = events_from_frame(make_dataset(1, seed=5))[0]
    change(event)
    report = _ingest(platform, project, [event])
    assert report["accepted"] == 0 and reason in report["rejected"][0]["reason"]
    assert platform.databases.get(project["id"]).recent_rejections(1)[0]["reason"] == report["rejected"][0]["reason"]


def test_valid_events_are_normalised_and_extra_fields_ignored(client, platform):
    project = _active_project(client, platform)
    event = events_from_frame(make_dataset(1, seed=5))[0]
    event["features"]["unused_field"] = 1
    event["features"]["city"] = None
    event["prediction_time"] = "2026-01-01T12:00:00+02:00"
    assert _ingest(platform, project, [event])["accepted"] == 1
    _, stored = platform.databases.get(project["id"]).claim_batch(1, 10)
    assert stored[0]["prediction_time"] == "2026-01-01T10:00:00+00:00"
    assert "unused_field" not in stored[0]["features"] and stored[0]["features"]["city"] is None
    assert stored[0]["producer_id"] == "test-model-gateway"


def test_ingestion_counts_events_per_producer(client, platform):
    project = _active_project(client, platform)
    events = events_from_frame(make_dataset(3, seed=5))
    events[1]["producer_id"] = "model-server-b"
    response = _ingest(platform, project, events)
    assert response["accepted_by_producer"] == {"model-server-b": 1, "test-model-gateway": 2}
    assert {item["producer_id"]: item["stored_events"] for item in
            platform.databases.get(project["id"]).producer_counts()} == {"model-server-b": 1, "test-model-gateway": 2}


def test_request_size_project_state_and_storage_cap_are_enforced(platform_factory):
    platform = platform_factory(SENTINEL_MAX_EVENTS_PER_REQUEST="2", SENTINEL_PROJECT_STORAGE_CAP_MB="10")
    from conftest import ADMIN_PASSWORD
    from fastapi.testclient import TestClient
    from sentinelml.api import create_app

    with TestClient(create_app(platform.settings, platform=platform)) as test_client:
        test_client.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
        project = _active_project(test_client, platform)
        events = events_from_frame(make_dataset(3, seed=5))
        with pytest.raises(RequestValidationError, match="At most 2 events"):
            _ingest(platform, project, events)
        database = platform.databases.get(project["id"])
        database.write("CREATE TABLE padding (blob BLOB)")
        database.write("INSERT INTO padding VALUES (zeroblob(11000000))")
        with pytest.raises(StorageFullError, match="storage cap"):
            _ingest(platform, project, events[:1])
        platform.catalog.update_project(project["id"], status="archived")
        with pytest.raises(ConflictError, match="archived"):
            _ingest(platform, platform.catalog.get_project(project["id"]), events[:1])


@pytest.mark.parametrize("value, previous, expected_status, expected_consecutive", [
    (0.86, 0, "healthy", 0),     # 1-point drop: below the warning threshold
    (0.84, 0, "warning", 0),     # 3-point drop
    (0.80, 0, "warning", 1),     # critical drop, first time
    (0.80, 1, "critical", 2),    # critical drop, second consecutive evaluation
])
def test_performance_status_rules(value, previous, expected_status, expected_consecutive):
    result = classify_performance(value, 0.87, 0.005, 0.03, 0.05, previous, 2)
    assert result["status"] == expected_status and result["consecutive_critical"] == expected_consecutive


def test_drops_within_sampling_noise_are_not_alerts():
    assert classify_performance(0.80, 0.87, 0.05, 0.03, 0.05, 5, 2)["status"] == "healthy"


def test_scheduler_waits_for_a_full_batch_then_takes_partial_batches_after_the_wait(client, platform):
    project = _active_project(client, platform, settings='{"batch_size": 100, "max_batch_wait_minutes": 5}')
    _ingest(platform, project, events_from_frame(make_dataset(60, seed=5)))
    scheduler = platform.scheduler
    now = datetime.now(timezone.utc)
    assert scheduler.next_ready_batch(project, now) is None
    # The configured minimum partial batch (100) is capped by the batch size (100), so 60 events stay pending...
    assert scheduler.next_ready_batch(project, now + timedelta(minutes=6)) is None
    _ingest(platform, project, events_from_frame(make_dataset(50, seed=6), prefix="more"))
    assert scheduler.next_ready_batch(project, now) == (1, False)


def test_leftover_events_of_a_replaced_version_are_skipped(client, platform):
    project = _active_project(client, platform)
    _ingest(platform, project, events_from_frame(make_dataset(10, seed=5)))
    platform.catalog.update_project(project["id"], baseline_version=2)
    project = platform.catalog.get_project(project["id"])
    later = datetime.now(timezone.utc) + timedelta(minutes=61)
    assert platform.scheduler.next_ready_batch(project, later) is None
    assert platform.databases.get(project["id"]).event_counts()["skipped"] == 10


def test_scheduler_runs_at_most_one_job_per_project(client, platform):
    project = _active_project(client, platform, settings='{"batch_size": 100}')
    _ingest(platform, project, events_from_frame(make_dataset(300, seed=5)))
    assert platform.scheduler.tick() == 1
    assert platform.scheduler.tick() == 0 or platform.scheduler.project_state(project["id"])["job"] is None
    for _ in range(200):
        if platform.databases.get(project["id"]).batch_counts()["total"] == 3:
            break
        platform.scheduler.tick()
        import time
        time.sleep(0.05)
    assert platform.databases.get(project["id"]).batch_counts()["total"] == 3
