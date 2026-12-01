"""End-to-end API flows with the fake sandbox and registry (flows 5.1-5.7, rules R1-R10)."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from conftest import (
    ADMIN_PASSWORD,
    TARGET,
    create_project,
    events_from_frame,
    frame_to_csv_bytes,
    make_dataset,
    rule_predictions,
)
from fastapi.testclient import TestClient
from sentinelml.api import create_app
from sentinelml.monitoring_job import run_monitoring_job

FAR_FUTURE = datetime.now(timezone.utc) + timedelta(days=1)


def _created(client, **arguments):
    response = create_project(client, **arguments)
    assert response.status_code == 201, response.text
    return response.json()


def _process_all_batches(platform, project_id):
    while True:
        project = platform.catalog.get_project(project_id)
        ready = platform.scheduler.next_ready_batch(project, FAR_FUTURE)
        if ready is None:
            return
        run_monitoring_job(platform, project_id, *ready)


def _send(client, project_id, api_key, frame, prefix, model_version=1, predictions=None):
    events = events_from_frame(frame, model_version, prefix, predictions)
    for start in range(0, len(events), 500):
        response = client.post(f"/api/projects/{project_id}/events", json={"events": events[start:start + 500]},
                               headers={"X-API-Key": api_key})
        assert response.status_code == 200, response.text
    return events


def _label(client, project_id, api_key, events, frame):
    labels = [{"event_id": event["event_id"], "label": label} for event, label in zip(events, frame[TARGET], strict=False)]
    response = client.post(f"/api/projects/{project_id}/labels", json={"labels": labels}, headers={"X-API-Key": api_key})
    assert response.status_code == 200, response.text
    return response.json()


def _deploy(client, project_id, api_key, version, status="deployed"):
    return client.post(f"/api/projects/{project_id}/deployments", headers={"X-API-Key": api_key},
                       json={"model_version": version, "status": status, "detail": "test model service"})


# ----- authentication -----
def test_dashboard_requires_sign_in_and_throttles_guessing(platform):
    with TestClient(create_app(platform.settings, platform=platform)) as anonymous:
        assert anonymous.get("/api/health").status_code == 200
        assert anonymous.get("/api/projects").status_code == 401
        for _ in range(5):
            assert anonymous.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401
        blocked = anonymous.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
        assert blocked.status_code == 401 and "Too many" in blocked.json()["detail"]


def test_sign_in_sets_an_http_only_session_cookie_and_sign_out_clears_it(client):
    assert client.get("/api/auth/me").json() == {"username": "admin"}
    assert client.get("/api/system").json()["capacity"]["max_projects"] == 5
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").json() == {"username": None}
    assert client.get("/api/projects").status_code == 401


def test_project_traffic_counts_arrivals_including_pending_events_and_zero_fills_gaps(client, platform, monkeypatch):
    created = _created(client)
    project_id, api_key = created["project"]["id"], created["api_key"]
    _deploy(client, project_id, api_key, 1)
    endpoint = f"/api/projects/{project_id}/traffic"
    now = datetime.now(timezone.utc).replace(microsecond=0)

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr("sentinelml.dashboard_views.datetime", FixedDatetime)
    with TestClient(create_app(platform.settings, platform=platform)) as anonymous:
        assert anonymous.get(endpoint).status_code == 401
        assert anonymous.get(endpoint, headers={"X-API-Key": api_key}).status_code == 401
    empty = client.get(endpoint).json()
    assert len(empty["points"]) == 60 and all(point["events"] == 0 for point in empty["points"])
    assert empty["last_received_at"] is None and empty["receiving"] is False

    frame = make_dataset(7, seed=19)
    events = _send(client, project_id, api_key, frame, "traffic")
    start = now - timedelta(hours=1)
    arrivals = [start - timedelta(seconds=1), start, start + timedelta(seconds=59),
                start + timedelta(minutes=1), now - timedelta(seconds=61), now - timedelta(seconds=1), now]
    database = platform.databases.get(project_id)
    for event, arrival in zip(events, arrivals, strict=True):
        database.write("UPDATE events SET received_at=? WHERE event_id=?", (arrival.isoformat(), event["event_id"]))
    database.write("UPDATE events SET state='batched' WHERE event_id=?", (events[1]["event_id"],))
    duplicate = client.post(f"/api/projects/{project_id}/events", json={"events": events}, headers={"X-API-Key": api_key})
    assert duplicate.status_code == 200

    other = _created(client, name="Other traffic")
    _deploy(client, other["project"]["id"], other["api_key"], 1)
    _send(client, other["project"]["id"], other["api_key"], make_dataset(3), "other")
    result = client.get(endpoint).json()
    assert result["start"] == start.isoformat() and result["end"] == now.isoformat()
    assert result["last_received_at"] == now.isoformat() and result["receiving"] is True
    assert len(result["points"]) == 60
    assert sum(point["events"] for point in result["points"]) == 5
    assert [point["events"] for point in result["points"][:3]] == [2, 1, 0]
    assert [point["events"] for point in result["points"][-2:]] == [1, 1]
    assert result["points"][-1]["timestamp"] == (now - timedelta(minutes=1)).isoformat()

    database.write("UPDATE events SET received_at=?", ((now - timedelta(seconds=61)).isoformat(),))
    idle = client.get(endpoint).json()
    assert idle["receiving"] is False and sum(point["events"] for point in idle["points"]) == 7
    database.write("UPDATE events SET received_at=? WHERE event_id=?",
                   ((now - timedelta(seconds=60)).isoformat(), events[0]["event_id"]))
    assert client.get(endpoint).json()["receiving"] is True


def test_producer_drift_preview_matches_real_warning_and_critical_without_side_effects(client, platform):
    created = _created(client, settings='{"batch_size": 500, "severe_feature_ratio": 0.5, "retraining_enabled": true}')
    project_id, api_key = created["project"]["id"], created["api_key"]
    _deploy(client, project_id, api_key, 1)
    root = f"/api/projects/{project_id}"
    headers = {"X-API-Key": api_key}
    database = platform.databases.get(project_id)
    assert client.get(f"{root}/monitoring-status").status_code == 401
    assert client.get(f"{root}/monitoring-status", headers={"X-API-Key": "wrong"}).status_code == 401
    initial = client.get(f"{root}/monitoring-status", headers=headers).json()
    assert initial["retraining_blocker"] is None and not initial["candidate_pending"]
    assert initial["min_labelled_events"] == 200 and initial["batch_size"] == 500
    assert "api_key_hash" not in initial and "feature_schema" not in initial
    invalid = client.post(f"{root}/drift-preview", headers=headers, json={"features": [{"age": "invalid"}]})
    assert invalid.status_code == 422
    assert client.post(f"{root}/drift-preview", headers=headers, json={"features": []}).status_code == 422
    assert client.post(f"{root}/drift-preview", json={"features": [{}]}).status_code == 401
    initial_activity = len(database.list_activity())
    warning = make_dataset(500, seed=18)
    warning["age"] += 35
    critical = warning.copy()
    critical["city"] = "west"
    for frame, expected in ((warning, "warning"), (critical, "critical")):
        rows = frame.drop(columns=TARGET).to_dict("records")
        preview = client.post(f"{root}/drift-preview", headers=headers, json={"features": rows})
        assert preview.status_code == 200, preview.text
        assert preview.json()["data_drift_status"] == expected
    assert database.event_counts()["received_total"] == 0
    assert database.latest_batch() is None and len(database.list_activity()) == initial_activity
    for frame, expected in ((warning, "warning"), (critical, "critical")):
        _send(client, project_id, api_key, frame, prefix=expected)
        run_monitoring_job(platform, project_id, 1, False)
        status = client.get(f"{root}/monitoring-status", headers=headers).json()
        assert status["latest_batch"]["data_drift_status"] == expected
    assert status["retraining_request"]["status"] == "waiting_for_labels"
    assert status["retraining_request"]["trigger_batch"] == 2
    assert status["events"]["pending"] == 0


def test_critical_alerts_across_projects_are_viewed_individually_and_preserve_history(client):
    first = _created(client, name="First")["project"]["id"]
    second = _created(client, name="Second")["project"]["id"]
    platform = client.app.state.platform
    first_db, second_db = platform.databases.get(first), platform.databases.get(second)
    first_db.add_activity("alert", "critical", "Critical drift", {"feature": "age"}, 1)
    first_db.add_activity("alert", "warning", "Warning drift")
    second_db.add_activity("retraining", "critical", "Training failed")
    assert client.post(f"/api/projects/{second}/archive").status_code == 200

    response = client.get("/api/alerts?limit=1").json()
    assert response["total"] == 2 and response["unread"] == 2 and len(response["items"]) == 1
    second_page = client.get("/api/alerts?limit=1&offset=1").json()
    assert second_page["items"][0]["project_id"] != response["items"][0]["project_id"]
    alert = response["items"][0]
    assert client.post(f"/api/alerts/{alert['project_id']}/{alert['id']}/viewed").status_code == 200
    assert client.post(f"/api/alerts/{alert['project_id']}/{alert['id']}/viewed").status_code == 200
    remaining = client.get("/api/alerts").json()
    assert remaining["unread"] == 1
    assert next(item for item in remaining["items"] if item["project_id"] == alert["project_id"])["viewed_at"]
    warning_id = next(item["id"] for item in first_db.list_activity() if item["title"] == "Warning drift")
    assert client.post(f"/api/alerts/{first}/{warning_id}/viewed").status_code == 404
    assert client.post("/api/alerts/viewed").status_code == 200
    assert client.get("/api/alerts").json()["unread"] == 0
    assert any(item["title"] == "Critical drift" for item in first_db.list_activity())
    assert any(item["title"] == "Training failed" for item in second_db.list_activity())
    client.post("/api/auth/logout")
    assert client.get("/api/alerts").status_code == 401
    assert client.post("/api/alerts/viewed").status_code == 401


# ----- project creation -----
@pytest.mark.parametrize("arguments, message", [
    ({"target_column": "missing"}, "no label column 'missing'"),
    ({"reference": make_dataset(50)}, "at least 1000 rows"),
    ({"primary_metric": "f1", "positive_label": ""}, "needs positive_label"),
    ({"primary_metric": "auc"}, "primary_metric must be one of"),
    ({"with_model": False}, "needs the current model"),
    ({"with_script": False, "settings": '{"retraining_enabled": true}'}, "needs a training script"),
    ({"settings": '{"batch_size": 10}'}, "batch_size=10 must be between"),
    ({"type_overrides": '{"nope": "numerical"}'}, "unknown feature column"),
])
def test_invalid_project_submissions_are_refused_with_the_reason(client, arguments, message):
    response = create_project(client, **arguments)
    assert response.status_code == 422 and message in response.json()["detail"]


def test_unsafe_model_archives_and_scripts_are_refused(client):
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../escape/MLmodel", "x")
    response = client.post("/api/projects", data={"name": "Zip", "target_column": TARGET},
                           files={"reference_data": ("r.csv", frame_to_csv_bytes(make_dataset(1200)), "text/csv"),
                                  "model": ("m.zip", buffer.getvalue(), "application/zip")})
    assert response.status_code == 422 and "Unsafe path" in response.json()["detail"]
    response = client.post("/api/projects", data={"name": "Script", "target_column": TARGET},
                           files={"reference_data": ("r.csv", frame_to_csv_bytes(make_dataset(1200)), "text/csv"),
                                  "model": ("m.zip", __import__("conftest").model_zip_bytes(), "application/zip"),
                                  "training_script": ("train.py", b"def fit(data):\n    pass\n", "text/x-python")})
    assert response.status_code == 422 and "train(training_data, target_column, parameters)" in response.json()["detail"]


def test_project_creation_builds_a_generated_baseline_and_returns_the_key_once(client, platform):
    created = _created(client)
    project = created["project"]
    assert created["api_key"].startswith(project["api_key_prefix"])
    assert "api_key" not in client.get(f"/api/projects/{project['id']}").json()
    assert project["status"] == "draft"
    detail = client.get(f"/api/projects/{project['id']}").json()
    assert detail["status"] == "active" and detail["baseline_version"] == 1 and detail["deployed_version"] is None
    assert [feature["type"] for feature in detail["feature_schema"]] == ["numerical", "numerical", "categorical", "categorical"]
    models = client.get(f"/api/projects/{project['id']}/models").json()
    version_one = models["versions"][0]
    assert version_one["deployment_status"] == "awaiting" and version_one["baseline"]["predictions_source"] == "generated"
    assert version_one["metrics"]["accuracy"] > 0.85
    assert platform.registry.production_version(detail["mlflow"]["model_name"]) == 1
    assert platform.sandbox.jobs[0]["kind"] == "reference"


def test_names_are_unique_and_the_project_limit_is_enforced(platform_factory):
    platform = platform_factory(SENTINEL_MAX_PROJECTS="1")
    with TestClient(create_app(platform.settings, platform=platform)) as client:
        client.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
        _created(client, name="Only")
        assert create_project(client, name="only").status_code == 409
        second = create_project(client, name="Second")
        assert second.status_code == 409 and "maximum of 1 projects" in second.json()["detail"]


def test_edit_project_details_preserves_identity_and_rejects_duplicate_names(client):
    first = _created(client, name="First")["project"]
    second = _created(client, name="Second")["project"]
    response = client.patch(f"/api/projects/{first['id']}", json={"name": "  Renamed  ", "description": "  Updated  "})
    assert response.status_code == 200
    edited = response.json()
    assert (edited["name"], edited["description"], edited["id"], edited["slug"], edited["mlflow"]) == (
        "Renamed", "Updated", first["id"], first["slug"], first["mlflow"])
    duplicate = client.patch(f"/api/projects/{first['id']}", json={"name": "second", "description": ""})
    assert duplicate.status_code == 409
    assert client.patch(f"/api/projects/{first['id']}", json={"name": " ", "description": ""}).status_code == 422
    assert client.patch(f"/api/projects/{first['id']}", json={"name": "Renamed", "description": "", "status": "active"}).status_code == 422
    assert client.get(f"/api/projects/{second['id']}").json()["name"] == "Second"


def test_monitoring_only_project_uses_uploaded_predictions_without_a_performance_baseline(client):
    reference = make_dataset(1200, seed=1)
    created = _created(client, with_model=False, with_script=False, reference=reference,
                       predictions=rule_predictions(reference))
    project_id, api_key = created["project"]["id"], created["api_key"]
    project = client.get(f"/api/projects/{project_id}").json()
    assert project["status"] == "active" and project["deployed_version"] == 1 and project["mlflow"] is None
    events = _send(client, project_id, api_key, make_dataset(500, seed=2), "m")
    _label(client, project_id, api_key, events, make_dataset(500, seed=2))
    platform = client.app.state.platform
    _process_all_batches(platform, project_id)
    summary = client.get(f"/api/projects/{project_id}/summary").json()
    assert summary["performance"]["status"] == "unknown" and "baseline" in summary["performance"]["reason"]
    assert client.post(f"/api/projects/{project_id}/models/1/rollback").status_code == 409


def test_project_summary_reports_production_data_before_any_batch(client, platform):
    created = _created(client)
    project_id, api_key = created["project"]["id"], created["api_key"]
    summary = client.get(f"/api/projects/{project_id}/summary").json()
    assert summary["production_data"]["status"] == "waiting"
    _send(client, project_id, api_key, make_dataset(1, seed=10), "single")
    summary = client.get(f"/api/projects/{project_id}/summary").json()
    assert summary["production_data"]["status"] == "receiving"
    platform.databases.get(project_id).write("UPDATE events SET received_at='2000-01-01T00:00:00+00:00'")
    summary = client.get(f"/api/projects/{project_id}/summary").json()
    assert summary["production_data"]["status"] == "stale"


def test_ingestion_api_reports_producer_counts(client, platform):
    created = _created(client)
    project_id, api_key = created["project"]["id"], created["api_key"]
    events = events_from_frame(make_dataset(2, seed=10))
    events[1]["producer_id"] = "model-server-b"
    response = client.post(f"/api/projects/{project_id}/events", json={"events": events},
                           headers={"X-API-Key": api_key})
    assert response.status_code == 200
    assert response.json()["accepted_by_producer"] == {"model-server-b": 1, "test-model-gateway": 1}
    ingestion = client.get(f"/api/projects/{project_id}/ingestion").json()
    assert {item["producer_id"]: item["stored_events"] for item in ingestion["producer_counts"]} == {
        "model-server-b": 1, "test-model-gateway": 1}


def test_disabled_mlflow_allows_monitoring_but_rejects_registry_model_upload(platform_factory):
    platform = platform_factory(SENTINEL_MLFLOW_ENABLED="false")
    with TestClient(create_app(platform.settings, platform=platform)) as client:
        client.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
        assert client.get("/api/system").json()["mlflow"]["enabled"] is False
        response = create_project(client)
        assert response.status_code == 422
        assert "external MLflow integration" in response.json()["detail"]
        reference = make_dataset(1200)
        created = _created(client, name="Monitoring only", with_model=False, with_script=False,
                           reference=reference, predictions=rule_predictions(reference))
        assert client.get(f"/api/projects/{created['project']['id']}").json()["status"] == "active"


def test_legacy_catalog_with_demo_column_still_accepts_new_projects(platform, client):
    platform.catalog.write("ALTER TABLE projects ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0")
    created = _created(client)
    assert client.get(f"/api/projects/{created['project']['id']}").json()["status"] == "active"


def test_monitoring_only_does_not_contact_registry_when_disabled(settings_factory, monkeypatch):
    import time
    from sentinelml.platform import SentinelPlatform
    from sentinelml.provisioning import provision_system

    settings = settings_factory(SENTINEL_MLFLOW_ENABLED="false", SENTINEL_SANDBOX_ENABLED="false")
    provision_system(settings)
    platform = SentinelPlatform(settings)
    def unexpected_registry_call():
        raise AssertionError("disabled registry must not be contacted")
    monkeypatch.setattr(platform.registry, "is_available", unexpected_registry_call)
    reference = make_dataset(1200)
    with TestClient(create_app(settings, platform=platform)) as client:
        client.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
        created = _created(client, with_model=False, with_script=False, reference=reference,
                           predictions=rule_predictions(reference))
        project_id = created["project"]["id"]
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            project = client.get(f"/api/projects/{project_id}").json()
            if project["status"] != "draft":
                break
            time.sleep(0.05)
        assert project["status"] == "active", project
        assert client.get("/api/system").json()["mlflow"]["enabled"] is False


def test_uploaded_predictions_that_disagree_with_the_model_fail_the_project(client):
    reference = make_dataset(1200, seed=1)
    wrong = ["yes"] * len(reference)
    created = _created(client, reference=reference, predictions=wrong)
    project = client.get(f"/api/projects/{created['project']['id']}").json()
    assert project["status"] == "failed" and "disagree with the model" in project["status_reason"]
    activity = client.get(f"/api/projects/{project['id']}/activity").json()
    assert activity[0]["severity"] == "critical"


def test_predictions_are_required_when_the_sandbox_is_unavailable(client, platform):
    platform.sandbox.available = False
    platform._sandbox_checked_at = 0
    response = create_project(client)
    assert response.status_code == 422 and "Upload reference predictions" in response.json()["detail"]


# ----- monitoring, labels and performance -----
def test_monitoring_flow_from_events_to_dashboard_views(client):
    created = _created(client, settings='{"batch_size": 500}')
    project_id, api_key = created["project"]["id"], created["api_key"]
    assert client.post(f"/api/projects/{project_id}/events", json={"events": []},
                       headers={"X-API-Key": "sml_wrong"}).status_code == 401
    assert _deploy(client, project_id, api_key, 1).json()["deployment_status"] == "deployed"
    healthy = make_dataset(1000, seed=2)
    events = _send(client, project_id, api_key, healthy, "h")
    platform = client.app.state.platform
    _process_all_batches(platform, project_id)
    assert client.get(f"/api/projects/{project_id}/summary").json()["performance"]["status"] == "unknown"
    original_snapshot = client.get(f"/api/projects/{project_id}/batches/1").json()["performance"]
    assert original_snapshot["evaluated_at"] is not None

    csv_labels = pd.DataFrame({"event_id": [event["event_id"] for event in events], "correct_label": healthy[TARGET]})
    report = client.post(f"/api/projects/{project_id}/labels",
                         files={"file": ("labels.csv", frame_to_csv_bytes(csv_labels), "text/csv")}, data={"replace": "false"}).json()
    assert report["matched"] == 1000 and report["unknown_event"] == 0
    _send(client, project_id, api_key, make_dataset(500, seed=3), "h2")
    _process_all_batches(platform, project_id)

    summary = client.get(f"/api/projects/{project_id}/summary").json()
    assert summary["overall_status"] == "Healthy" and summary["data_drift"]["status"] == "healthy"
    assert summary["performance"]["status"] == "healthy" and summary["performance"]["labelled_events"] == 1000
    assert summary["batches"]["total"] == 3 and summary["events"]["received_total"] == 1500
    batch = client.get(f"/api/projects/{project_id}/batches/1").json()
    assert batch["labels"]["labelled"] == 500 and batch["labels"]["metrics"]["accuracy"] > 0.8
    assert batch["performance"] == original_snapshot
    assert client.get(f"/api/projects/{project_id}/batches/3").json()["performance"]["labelled_events"] == 1000
    assert set(batch["distributions"]) == {"age", "monthly_spend", "city", "plan"}
    assert "js_divergence" in batch["features"][0] and batch["distributions"]["age"]["type"] == "numerical"
    charts = client.get(f"/api/projects/{project_id}/charts/global").json()
    assert len(charts["data_drift"]) == 3 and charts["label_coverage"][0]["labelled"] == 500
    assert client.get(f"/api/projects/{project_id}/charts/features").json()["series"]["age"]["psi"]
    assert client.get(f"/api/projects/{project_id}/feature-importance").json()["total_features"] == 4
    labels_view = client.get(f"/api/projects/{project_id}/labels").json()
    assert labels_view["labelled"] == 1000 and labels_view["uploads"][0]["source"] == "dashboard"
    assert client.get(f"/api/projects/{project_id}/batches/99").status_code == 404
    platform.databases.get(project_id).write("DELETE FROM performance_evaluations WHERE batch_number=?", (1,))
    assert client.get(f"/api/projects/{project_id}/batches/1").json()["performance"]["evaluated_at"] is None


def test_labels_with_unknown_values_or_events_are_reported_not_stored(client):
    created = _created(client)
    project_id, api_key = created["project"]["id"], created["api_key"]
    events = _send(client, project_id, api_key, make_dataset(3, seed=2), "x")
    report = client.post(f"/api/projects/{project_id}/labels", headers={"X-API-Key": api_key}, json={"labels": [
        {"event_id": events[0]["event_id"], "label": "maybe"}, {"event_id": "ghost", "label": "no"},
        {"event_id": events[1]["event_id"], "label": "no"}]}).json()
    assert (report["matched"], report["invalid_label"], report["unknown_event"]) == (1, 1, 1)
    bad_csv = client.post(f"/api/projects/{project_id}/labels", files={"file": ("l.csv", b"id,value\n1,2\n", "text/csv")})
    assert bad_csv.status_code == 422 and "event_id and correct_label" in bad_csv.json()["detail"]


# ----- drift, retraining, approval, deployment, rollback -----
def test_waiting_retraining_does_not_start_if_mlflow_is_disabled(client):
    from dataclasses import replace

    created = _created(client, settings='{"batch_size": 500, "retraining_enabled": true}')
    project_id, api_key = created["project"]["id"], created["api_key"]
    platform = client.app.state.platform
    _deploy(client, project_id, api_key, 1)
    drifted = make_dataset(500, seed=3, drifted=True)
    events = _send(client, project_id, api_key, drifted, "drift")
    _process_all_batches(platform, project_id)
    assert client.get(f"/api/projects/{project_id}/summary").json()["retraining"]["status"] == "waiting_for_labels"
    enabled_settings = platform.settings
    platform.settings = replace(enabled_settings, mlflow_enabled=False)
    _label(client, project_id, api_key, events, drifted)
    request = client.get(f"/api/projects/{project_id}/summary").json()["retraining"]
    assert request["status"] == "requested" and "MLflow integration disabled" in request["detail"]
    assert not any(job["kind"] == "train" for job in platform.sandbox.jobs)
    platform.settings = enabled_settings
    platform.retraining.recheck_waiting(platform.project(project_id))
    assert client.get(f"/api/projects/{project_id}/summary").json()["retraining"]["status"] == "candidate_ready"


def test_full_lifecycle_drift_to_retraining_to_approval_to_rollback(client):
    created = _created(client, settings='{"batch_size": 500, "retraining_enabled": true, "cooldown_batches": 3}')
    project_id, api_key = created["project"]["id"], created["api_key"]
    platform = client.app.state.platform
    _deploy(client, project_id, api_key, 1)
    _send(client, project_id, api_key, make_dataset(500, seed=2), "normal")
    _process_all_batches(platform, project_id)

    drifted = make_dataset(500, seed=3, drifted=True)
    drifted_events = _send(client, project_id, api_key, drifted, "drift1")
    _process_all_batches(platform, project_id)
    summary = client.get(f"/api/projects/{project_id}/summary").json()
    assert summary["data_drift"]["status"] == "critical" and summary["overall_status"] == "Critical"
    request = summary["retraining"]
    assert request["status"] == "waiting_for_labels" and request["trigger"] == "data_drift"
    assert "0 of 200" in request["detail"]
    assert client.get(f"/api/projects/{project_id}/batches/2").json()["action"].startswith("Retraining waiting for labels")

    _label(client, project_id, api_key, drifted_events, drifted)
    request = client.get(f"/api/projects/{project_id}/summary").json()["retraining"]
    assert request["status"] == "candidate_ready" and request["candidate_version"] == 2
    train_job = platform.sandbox.jobs[-1]
    assert train_job["kind"] == "train" and {"train.py", "holdout.csv", "training_data.csv", "current_model"} <= set(train_job["inputs"])

    models = client.get(f"/api/projects/{project_id}/models").json()
    candidate = models["versions"][0]
    assert candidate["approval_status"] == "pending" and candidate["comparison"]["eligible"]
    assert candidate["mlflow_url"].endswith("/versions/2")
    assert client.post(f"/api/projects/{project_id}/models/1/approve").status_code == 409

    approved = client.post(f"/api/projects/{project_id}/models/2/approve").json()
    assert approved["deployment_status"] == "awaiting" and approved["decided_by"] == "admin"
    model_name = client.get(f"/api/projects/{project_id}").json()["mlflow"]["model_name"]
    assert platform.registry.production_version(model_name) == 2
    assert client.get(f"/api/projects/{project_id}").json()["baseline_version"] == 1

    assert _deploy(client, project_id, api_key, 2).json()["deployment_status"] == "deployed"
    project = client.get(f"/api/projects/{project_id}").json()
    assert (project["deployed_version"], project["baseline_version"]) == (2, 2)
    versions = {version["version"]: version for version in client.get(f"/api/projects/{project_id}/models").json()["versions"]}
    assert versions[1]["stage"] == "archived" and versions[1]["deployment_status"] == "replaced"
    assert versions[2]["stage"] == "production"

    _send(client, project_id, api_key, make_dataset(500, seed=4, drifted=True), "after", model_version=2)
    _process_all_batches(platform, project_id)
    assert client.get(f"/api/projects/{project_id}/summary").json()["data_drift"]["status"] == "healthy"

    assert client.post(f"/api/projects/{project_id}/models/2/rollback").status_code == 409
    assert client.post(f"/api/projects/{project_id}/models/1/rollback").json()["deployment_status"] == "awaiting"
    _deploy(client, project_id, api_key, 1)
    versions = {version["version"]: version for version in client.get(f"/api/projects/{project_id}/models").json()["versions"]}
    assert versions[2]["deployment_status"] == "rolled_back" and versions[1]["deployment_status"] == "deployed"
    titles = [item["title"] for item in client.get(f"/api/projects/{project_id}/activity?limit=100").json()]
    assert any(title.startswith("Rolled back to v1") for title in titles)
    assert any(title.startswith("Candidate v2 is ready") for title in titles)


def test_worse_candidates_are_rejected_and_failures_are_visible(client):
    created = _created(client, settings='{"batch_size": 500, "retraining_enabled": true, "cooldown_batches": 1}')
    project_id, api_key = created["project"]["id"], created["api_key"]
    platform = client.app.state.platform
    _deploy(client, project_id, api_key, 1)
    platform.sandbox.candidate_gain = -0.05
    for round_number in range(2):
        drifted = make_dataset(500, seed=10 + round_number, drifted=True)
        _label(client, project_id, api_key, _send(client, project_id, api_key, drifted, f"d{round_number}"), drifted)
        if round_number == 1:
            platform.sandbox.fail_next_job = "out of memory"
        _process_all_batches(platform, project_id)
    requests = client.get(f"/api/projects/{project_id}/models").json()["retraining_requests"]
    assert [request["status"] for request in requests] == ["failed", "rejected"]
    assert "out of memory" in requests[0]["detail"]
    rejected = client.get(f"/api/projects/{project_id}/models").json()["versions"][0]
    assert rejected["stage"] == "rejected" and rejected["approval_status"] == "not_eligible"
    critical = [item for item in client.get(f"/api/projects/{project_id}/activity").json() if item["severity"] == "critical"]
    assert any("failed" in item["title"] for item in critical)


def test_cooldown_and_open_candidates_block_new_retraining(client):
    created = _created(client, settings='{"batch_size": 500, "retraining_enabled": true, "cooldown_batches": 5}')
    project_id, api_key = created["project"]["id"], created["api_key"]
    platform = client.app.state.platform
    _deploy(client, project_id, api_key, 1)
    for round_number in range(3):
        drifted = make_dataset(500, seed=20 + round_number, drifted=True)
        _label(client, project_id, api_key, _send(client, project_id, api_key, drifted, f"c{round_number}"), drifted)
        _process_all_batches(platform, project_id)
    actions = [batch["action"] for batch in client.get(f"/api/projects/{project_id}/batches").json()["items"]]
    assert sum(action.startswith("Retraining") for action in actions) == 1
    assert any("awaiting approval" in action for action in actions)
    assert client.post(f"/api/projects/{project_id}/models/2/decline").json()["stage"] == "rejected"
    assert client.post(f"/api/projects/{project_id}/models/2/approve").status_code == 409


def test_failed_deployments_are_recorded_and_unknown_versions_refused(client):
    created = _created(client)
    project_id, api_key = created["project"]["id"], created["api_key"]
    failed = _deploy(client, project_id, api_key, 1, status="failed").json()
    assert failed["deployment_status"] == "failed"
    assert _deploy(client, project_id, api_key, 9).status_code == 404
    assert client.post(f"/api/projects/{project_id}/deployments", json={"model_version": 1, "status": "deployed"}).status_code == 401


# ----- settings and project state -----
def test_settings_updates_are_validated(client):
    project_id = _created(client, with_script=False)["project"]["id"]
    assert client.patch(f"/api/projects/{project_id}/settings", json={"batch_size": 42}).status_code == 422
    refused = client.patch(f"/api/projects/{project_id}/settings", json={"retraining_enabled": True})
    assert refused.status_code == 422 and "training script" in refused.json()["detail"]
    updated = client.patch(f"/api/projects/{project_id}/settings", json={"batch_size": 1000, "psi_threshold": 0.3}).json()
    assert updated["settings"]["batch_size"] == 1000 and updated["settings"]["psi_threshold"] == 0.3


def test_pause_resume_archive_delete_and_key_rotation(client):
    created = _created(client)
    project_id, api_key = created["project"]["id"], created["api_key"]
    platform = client.app.state.platform
    assert client.post(f"/api/projects/{project_id}/pause").json()["status"] == "paused"
    _send(client, project_id, api_key, make_dataset(500, seed=2), "p")
    assert platform.scheduler.tick() == 0
    assert client.get(f"/api/projects/{project_id}/summary").json()["overall_status"] == "Paused"
    assert client.post(f"/api/projects/{project_id}/resume").json()["status"] == "active"
    assert client.delete(f"/api/projects/{project_id}").status_code == 409

    new_key = client.post(f"/api/projects/{project_id}/api-key").json()["api_key"]
    old_key_post = client.post(f"/api/projects/{project_id}/events", json={"events": []}, headers={"X-API-Key": api_key})
    assert old_key_post.status_code == 401
    assert client.post(f"/api/projects/{project_id}/archive").json()["status"] == "archived"
    archived_post = client.post(f"/api/projects/{project_id}/events", headers={"X-API-Key": new_key},
                                json={"events": events_from_frame(make_dataset(1, seed=3))})
    assert archived_post.status_code == 409
    assert client.delete(f"/api/projects/{project_id}").status_code == 204
    assert client.get(f"/api/projects/{project_id}").status_code == 404
    assert not platform.settings.database.project_path(project_id).exists()
