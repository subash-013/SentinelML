import pandas as pd
import pytest
from fastapi.testclient import TestClient

from demo.dataset import FEATURES, TARGET
from demo.settings import load_settings
from demo.traffic import TrafficGenerator, create_traffic_app
from demo.live_profile import build_profile
from demo.scenario import StagedScenario, candidate_batches


def test_standalone_controls_require_token_and_change_traffic_state(monkeypatch, tmp_path):
    monkeypatch.setenv("DEMO_CONTROL_TOKEN", "test-token")
    monkeypatch.setenv("DEMO_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEMO_OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setenv("DEMO_PROJECT_ID", "7")
    data_dir = tmp_path / "demo"
    data_dir.mkdir()
    frame = pd.DataFrame([{**{name: "1" for name in FEATURES}, TARGET: "<=50K"}])
    frame.to_csv(data_dir / "normal_pool.csv", index=False)
    frame.to_csv(data_dir / "drifted_pool.csv", index=False)
    monkeypatch.setattr(TrafficGenerator, "start_background_threads", lambda self: None)
    with TestClient(create_traffic_app(load_settings())) as client:
        assert client.get("/").status_code == 200
        assert client.post("/start").status_code == 401
        assert client.post("/start-scenario").status_code == 401
        headers = {"X-Demo-Token": "test-token"}
        assert client.post("/start", headers=headers).json()["running"] is True
        assert client.post("/inject-drift", headers=headers).json()["drift_injected"] is True
        assert client.post("/stop", headers=headers).json()["running"] is False
        assert client.get("/labels", headers=headers).status_code == 404
        assert client.get("/labels").status_code == 401


def test_traffic_records_labels_for_manual_upload(monkeypatch, tmp_path):
    monkeypatch.setenv("DEMO_CONTROL_TOKEN", "test-token")
    monkeypatch.setenv("DEMO_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEMO_OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setenv("DEMO_PROJECT_ID", "7")
    data_dir = tmp_path / "demo"
    data_dir.mkdir()
    frame = pd.DataFrame([{**{name: "1" for name in FEATURES}, TARGET: "<=50K"}])
    frame.to_csv(data_dir / "normal_pool.csv", index=False)
    frame.to_csv(data_dir / "drifted_pool.csv", index=False)
    generator = TrafficGenerator(load_settings())

    class Response:
        def raise_for_status(self): pass
        def json(self): return {"model_version": 1}

    calls = []
    def post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr(generator._session, "post", post)
    generator._send_one()
    labels = pd.read_csv(generator.labels_path)
    assert labels.to_dict("records") == [{"event_id": calls[0][1]["json"]["event_id"], "correct_label": "<=50K"}]
    assert len(calls) == 1 and calls[0][0].endswith("/predict")
    generator._send_one()
    assert len(pd.read_csv(generator.labels_path)) == 2
    with TestClient(create_traffic_app(load_settings())) as client:
        assert client.get("/labels").status_code == 401
        response = client.get("/labels", headers={"X-Demo-Token": "test-token"})
        assert response.status_code == 200 and "correct_label" in response.text


def test_label_write_failure_stops_traffic(monkeypatch, tmp_path):
    monkeypatch.setenv("DEMO_CONTROL_TOKEN", "test-token")
    monkeypatch.setenv("DEMO_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEMO_OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setenv("DEMO_PROJECT_ID", "7")
    data_dir = tmp_path / "demo"
    data_dir.mkdir()
    frame = pd.DataFrame([{**{name: "1" for name in FEATURES}, TARGET: "<=50K"}])
    frame.to_csv(data_dir / "normal_pool.csv", index=False)
    frame.to_csv(data_dir / "drifted_pool.csv", index=False)
    generator = TrafficGenerator(load_settings())
    generator.labels_path = generator.settings.output_dir
    generator.running = True

    class Response:
        def raise_for_status(self): pass
        def json(self): return {"model_version": 1}

    monkeypatch.setattr(generator._session, "post", lambda *args, **kwargs: Response())
    generator._send_one()
    assert not generator.running
    assert "Cannot record label" in generator.last_error


@pytest.fixture
def staged_generator(monkeypatch, tmp_path):
    monkeypatch.setenv("DEMO_CONTROL_TOKEN", "test-token")
    monkeypatch.setenv("DEMO_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEMO_OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setenv("DEMO_PROJECT_ID", "7")
    monkeypatch.setenv("DEMO_REQUESTS_PER_SECOND", "100000")
    data_dir = tmp_path / "demo"
    data_dir.mkdir()
    normal = pd.DataFrame([{**{name: "value" for name in FEATURES},
                            "age": 20 + i, "education-num": 8 + i % 8, TARGET: "<=50K"} for i in range(40)])
    normal.to_csv(data_dir / "normal_pool.csv", index=False)
    normal.assign(age=normal.age + 25).to_csv(data_dir / "drifted_pool.csv", index=False)
    return TrafficGenerator(load_settings())


def scenario_status(sent, severity="critical"):
    batch_number = sent // 100
    return {
        "status": "active", "deployed_version": 1, "baseline_version": 1, "batch_size": 100,
        "events": {"received_total": sent, "pending": 0}, "monitoring": {"job": None, "last_error": None},
        "retraining_blocker": None, "candidate_pending": False, "cooldown_remaining_batches": 0,
        "min_labelled_events": 200,
        "latest_batch": {"batch_number": batch_number, "n_events": 100, "model_version": 1,
                         "data_drift_status": "warning" if batch_number == 1 else severity,
                         "n_drifted": 1 if batch_number == 1 else 6, "n_features": 14,
                         "action": "Retraining waiting for labels"} if batch_number else None,
        "retraining_request": {"id": 8, "status": "waiting_for_labels", "trigger_batch": 2,
                               "data_since_batch": 1, "model_version": 1} if batch_number >= 2 else None,
    }


@pytest.mark.parametrize("request_status, phase", [
    ("waiting_for_labels", "awaiting_labels"), ("candidate_ready", "awaiting_approval"),
])
def test_staged_demo_verifies_order_saves_replay_and_keeps_labels_manual(staged_generator, monkeypatch, request_status, phase):
    generator = staged_generator
    scenario = StagedScenario(generator)
    frames = {stage: generator.pools["normal"].frame.sample(n=100, replace=True, random_state=1).assign(age=age)
              for stage, age in (("warning", 50), ("critical", 80))}
    monkeypatch.setattr(scenario, "_calibrate", lambda size, version: frames)
    sent = []

    def send(sample):
        sent.append(sample)
        generator.model_version = 1
        return True

    monkeypatch.setattr(generator, "_send_one", send)
    def snapshot(path):
        state = scenario_status(len(sent))
        if state["retraining_request"]:
            state["retraining_request"].update(status=request_status, candidate_version=2)
        return state

    monkeypatch.setattr(scenario, "_api", snapshot)
    scenario.run()
    result = scenario.status()
    assert result["phase"] == phase and result["request_id"] == 8
    assert result["sent"] == result["total"] == 300 and not generator.running and not generator.drift_injected
    assert [batch["status"] for batch in result["batches"]] == ["warning", "critical", "critical"]
    assert [sample[0]["age"] for sample in sent] == [50] * 100 + [80] * 200
    assert not generator.labels_path.exists()
    directory = generator.settings.output_dir / "staged-scenario"
    assert (directory / "manifest.json").is_file()
    assert len(pd.read_csv(directory / "critical.csv")) == 100
    replay = StagedScenario(generator)
    paths = []

    def preview(path, features):
        paths.append(path)
        return {"model_version": 1, "data_drift_status": "warning" if features[0]["age"] == 50 else "critical"}

    monkeypatch.setattr(replay, "_api", preview)
    reused = replay._calibrate(100, 1)
    assert replay.status()["source"] == "saved" and paths == ["drift-preview", "drift-preview"]
    assert reused["critical"]["age"].tolist() == [80] * 100


@pytest.mark.parametrize("failure", ["wrong_severity", "blocked", "cancelled"])
def test_staged_demo_stops_on_blockers_mismatch_or_cancellation(staged_generator, monkeypatch, failure):
    generator = staged_generator
    scenario = StagedScenario(generator)
    frame = generator.pools["normal"].frame.sample(n=100, replace=True)
    monkeypatch.setattr(scenario, "_calibrate", lambda size, version: {"warning": frame, "critical": frame})
    sent = []

    def send(sample):
        sent.append(sample)
        generator.model_version = 1
        if failure == "cancelled":
            scenario.cancelled.set()
        return True

    def snapshot(path):
        status = scenario_status(len(sent), severity="healthy")
        if failure == "blocked":
            status["retraining_blocker"] = "retraining disabled"
        return status

    monkeypatch.setattr(generator, "_send_one", send)
    monkeypatch.setattr(scenario, "_api", snapshot)
    scenario.run()
    assert scenario.status()["phase"] == ("cancelled" if failure == "cancelled" else "failed")
    assert not scenario.active and not generator.running
    assert not (generator.settings.output_dir / "staged-scenario" / "manifest.json").exists()
    if failure == "blocked":
        assert not sent


def test_calibration_previews_real_rows_and_controls_cannot_interleave(staged_generator, monkeypatch):
    generator = staged_generator
    scenario = StagedScenario(generator)
    calls = []

    def preview(path, features):
        calls.append(features)
        return {"model_version": 1, "data_drift_status": "warning" if len(calls) == 1 else "critical"}

    monkeypatch.setattr(scenario, "_api", preview)
    selected = scenario._calibrate(100, 1)
    assert set(selected) == {"warning", "critical"}
    assert all(len(batch) == 100 for batch in calls)
    original_rows = set(map(tuple, pd.concat([pool.frame for pool in generator.pools.values()]).to_numpy()))
    assert all(tuple(row) in original_rows for frame in candidate_batches(
        generator.pools["normal"].frame, generator.pools["drifted"].frame, 100) for row in frame.to_numpy())
    generator.scenario = scenario
    from fastapi import HTTPException
    for action in ("start", "inject-drift", "reset-drift", "start-scenario"):
        with pytest.raises(HTTPException) as error:
            generator.control(action)
        assert error.value.status_code == 409
    generator.control("stop")
    assert scenario.cancelled.is_set()


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload, self.status_code = payload, status_code

    def json(self):
        return self.payload


def fake_sentinel(served, monitored, previews):
    """Model service reports `served`; SentinelML monitors `monitored`; drift-preview rates by mean age."""
    def request(method, url, **kwargs):
        if url.endswith("/health"):
            return FakeResponse({"model_version": served()})
        if url.endswith("/monitoring-status"):
            return FakeResponse({"status": "active", "deployed_version": monitored(), "baseline_version": monitored(),
                                 "batch_size": 100, "events": {"pending": 30}})
        ages = [float(row["age"]) for row in kwargs["json"]["features"]]
        mean = sum(ages) / len(ages)
        previews.append(mean)
        status, psi = ("healthy", abs(mean - 40) / 100) if abs(mean - 40) < 5 else (
            ("warning", 0.15) if abs(mean - 40) < 12 else ("critical", 0.5))
        return FakeResponse({"model_version": monitored(), "data_drift_status": status, "global_psi": psi})
    return request


def test_manual_traffic_fits_the_served_model_with_occasional_warning_batches(staged_generator, monkeypatch):
    generator = staged_generator
    directory = generator.settings.output_dir / "staged-scenario"
    directory.mkdir(parents=True)
    shifted = generator.pools["normal"].frame.assign(age=40)
    shifted.to_csv(directory / "warning.csv", index=False)
    shifted.to_csv(directory / "critical.csv", index=False)
    previews = []
    monkeypatch.setattr(generator._session, "request", fake_sentinel(lambda: 2, lambda: 2, previews))
    profile = build_profile(generator)
    assert profile.model_version == 2 and profile.sources["healthy"] == "staged demo traffic"
    assert profile.sources["warning"] and profile.sources["warning"].startswith("staged demo traffic + ")
    profile.warning_probability = 1.0
    rows = [float(profile.next_row()[0]["age"]) for _ in range(170)]
    assert set(rows[:70]) == {40.0}  # completes the 30 pending events to a whole healthy batch first
    assert sum(rows[70:]) / 100 != 40 and profile.blocks == {"healthy": 1, "warning": 1}


def test_manual_traffic_waits_for_monitoring_and_refits_when_the_model_changes(staged_generator, monkeypatch):
    generator = staged_generator
    versions = {"served": 2, "monitored": 1}
    monkeypatch.setattr(generator._session, "request", fake_sentinel(
        lambda: versions["served"], lambda: versions["monitored"], []))
    generator.pools["normal"] = type(generator.pools["normal"])(generator.pools["normal"].frame.assign(age=40), 1)
    assert not generator._profile_ready() and "waiting for SentinelML" in generator.profile_state
    versions["monitored"] = 2
    assert generator._profile_ready() and generator.profile.model_version == 2
    generator.model_version = 3
    versions.update(served=3, monitored=3)
    assert generator._profile_ready() and generator.profile.model_version == 3


@pytest.mark.parametrize("received, kept", [(0, False), (300, True)])
def test_labels_from_a_previous_sentinelml_project_are_dropped_on_start(staged_generator, monkeypatch, received, kept):
    generator = staged_generator
    generator.labels_path.write_text("event_id,correct_label\nold-event,<=50K\n")
    monkeypatch.setattr(generator._session, "get", lambda url, **kwargs: FakeResponse({"events": {"received_total": received}}))
    monkeypatch.setattr(generator, "_profile_ready", lambda: False)
    generator.control("start")
    assert generator.labels_path.exists() is kept


def test_clear_labels_starts_a_fresh_labels_file(staged_generator):
    generator = staged_generator
    generator.labels_path.write_text("event_id,correct_label\nold-event,<=50K\n")
    generator.counters["labels_recorded"] = 1
    generator.control("clear-labels")
    assert not generator.labels_path.exists() and generator.counters["labels_recorded"] == 0
