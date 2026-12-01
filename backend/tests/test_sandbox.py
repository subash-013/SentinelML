"""The sandbox job script and runner. The script runs here without Docker; SENTINEL_TEST_DOCKER=1 adds a real container run."""
import importlib
import json
import os
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest
from conftest import FEATURE_COLUMNS, TARGET, make_dataset
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
TRAINING_SCRIPT = b'''
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


def train(training_data, target_column, parameters):
    assert set(training_data["sentinel_source"]) == {"reference", "recent"}
    pipeline = Pipeline([
        ("prep", ColumnTransformer([("num", StandardScaler(), ["age", "monthly_spend"]),
                                    ("cat", OneHotEncoder(handle_unknown="ignore"), ["city", "plan"])])),
        ("model", LogisticRegression(max_iter=int(parameters["max_iter"]))),
    ])
    return pipeline.fit(training_data[["age", "monthly_spend", "city", "plan"]], training_data[target_column])
'''
SCHEMA = [{"name": "age", "type": "numerical"}, {"name": "monthly_spend", "type": "numerical"},
          {"name": "city", "type": "categorical"}, {"name": "plan", "type": "categorical"}]


@pytest.fixture
def sandbox_module(tmp_path, monkeypatch):
    """Load sandbox_job.py the way the image does: next to metrics.py and model_wrapper.py."""
    image_dir = tmp_path / "opt_sentinel"
    image_dir.mkdir()
    for source in (BACKEND_DIR / "sandbox" / "sandbox_job.py", BACKEND_DIR / "sandbox" / "model_wrapper.py",
                   BACKEND_DIR / "sentinelml" / "metrics.py"):
        shutil.copy2(source, image_dir / source.name)
    monkeypatch.syspath_prepend(str(image_dir))
    for name in ("sandbox_job", "metrics", "model_wrapper", "train"):
        sys.modules.pop(name, None)
    module = importlib.import_module("sandbox_job")
    monkeypatch.setattr(module, "INPUT_DIR", tmp_path / "input")
    monkeypatch.setattr(module, "OUTPUT_DIR", tmp_path / "output")
    (tmp_path / "input").mkdir()
    (tmp_path / "output").mkdir()
    yield module
    for name in ("sandbox_job", "metrics", "model_wrapper", "train"):
        sys.modules.pop(name, None)


def _job(kind, **extra):
    return {"kind": kind, "target_column": TARGET, "label_values": ["no", "yes"], "positive_label": "yes",
            "primary_metric": "accuracy", "feature_schema": SCHEMA, "importance": {"repeats": 2, "sample_size": 300},
            "seed": 1, **extra}


def _save_current_model(directory: Path):
    import mlflow.sklearn
    from sklearn.dummy import DummyClassifier

    model = DummyClassifier(strategy="constant", constant="no").fit(make_dataset(50)[FEATURE_COLUMNS], make_dataset(50)[TARGET])
    mlflow.sklearn.save_model(model, str(directory), serialization_format="cloudpickle")


def test_training_job_scores_both_models_on_the_same_holdout_and_saves_an_mlflow_model(sandbox_module, tmp_path):
    input_dir = tmp_path / "input"
    training = make_dataset(800, seed=1)
    training["sentinel_source"] = ["reference"] * 400 + ["recent"] * 400
    training.to_csv(input_dir / "training_data.csv", index=False)
    make_dataset(300, seed=2).to_csv(input_dir / "holdout.csv", index=False)
    make_dataset(200, seed=3).to_csv(input_dir / "baseline_rows.csv", index=False)
    (input_dir / "train.py").write_bytes(TRAINING_SCRIPT)
    _save_current_model(input_dir / "current_model")
    job = _job("train", training_file="training_data.csv", holdout_file="holdout.csv", baseline_file="baseline_rows.csv",
               current_model_dir="current_model", script_file="train.py", parameters={"max_iter": 300})
    (input_dir / "job.json").write_text(json.dumps(job))

    assert sandbox_module.main() == 0
    result = json.loads((tmp_path / "output" / "result.json").read_text())
    assert result["candidate_metrics"]["accuracy"] > result["current_metrics"]["accuracy"]
    assert result["current_metrics"]["recall"] == 0.0
    assert {row["feature"] for row in result["importance"]} == set(FEATURE_COLUMNS)
    assert (tmp_path / "output" / "candidate_model" / "MLmodel").is_file()
    predictions = pd.read_csv(tmp_path / "output" / "baseline_predictions.csv")
    assert len(predictions) == 200 and set(predictions["sentinel_prediction"]) <= {"yes", "no"}

    import mlflow.pyfunc

    reloaded = mlflow.pyfunc.load_model(str(tmp_path / "output" / "candidate_model"))
    assert len(reloaded.predict(make_dataset(5)[FEATURE_COLUMNS])) == 5


def test_reference_job_predicts_and_measures_the_baseline(sandbox_module, tmp_path):
    input_dir = tmp_path / "input"
    make_dataset(300, seed=4).to_csv(input_dir / "reference.csv", index=False)
    _save_current_model(input_dir / "model")
    (input_dir / "job.json").write_text(json.dumps(_job("reference", model_dir="model", reference_file="reference.csv")))
    assert sandbox_module.main() == 0
    result = json.loads((tmp_path / "output" / "result.json").read_text())
    assert 0 < result["metrics"]["accuracy"] < 1 and len(result["importance"]) == 4
    assert len(pd.read_csv(tmp_path / "output" / "predictions.csv")) == 300


def test_broken_training_scripts_fail_the_job_with_a_traceback(sandbox_module, tmp_path, capsys):
    input_dir = tmp_path / "input"
    make_dataset(50).assign(sentinel_source="recent").to_csv(input_dir / "training_data.csv", index=False)
    (input_dir / "train.py").write_text("def train(training_data, target_column, parameters):\n    raise ValueError('bad data')\n")
    (input_dir / "job.json").write_text(json.dumps(_job("train", training_file="training_data.csv", script_file="train.py")))
    assert sandbox_module.main() == 1
    assert "ValueError: bad data" in capsys.readouterr().err
    assert not (tmp_path / "output" / "result.json").exists()


def test_runner_checks_the_token_and_job_folders(settings_factory):
    from sentinelml.sandbox_runner import create_runner_app
    from sentinelml.secrets_store import read_or_create_secret

    settings = settings_factory()
    token = read_or_create_secret(settings.secrets_dir, "sandbox_token")
    with TestClient(create_runner_app(settings)) as runner:
        submission = {"job_id": "p1-train-0123456789ab", "project_id": 1, "requirements": "", "timeout_seconds": 60}
        assert runner.post("/jobs", json=submission).status_code == 401
        missing = runner.post("/jobs", json=submission, headers={"X-Sandbox-Token": token})
        assert missing.status_code == 422 and "no input/job.json" in missing.json()["detail"]
        bad_id = runner.post("/jobs", json={**submission, "job_id": "../../etc"}, headers={"X-Sandbox-Token": token})
        assert bad_id.status_code == 422
        assert runner.get("/jobs/unknown", headers={"X-Sandbox-Token": token}).status_code == 404


@pytest.mark.skipif(os.environ.get("SENTINEL_TEST_DOCKER") != "1", reason="set SENTINEL_TEST_DOCKER=1 to run a real container")
def test_real_container_job_is_isolated(settings_factory, tmp_path):
    from sentinelml.sandbox_runner import JobSubmission, SandboxRunner

    settings = settings_factory(SENTINEL_STACK_NAME="sentinelml-test", SENTINEL_SANDBOX_MOUNT_MODE="bind",
                                SENTINEL_SANDBOX_HOST_DATA_DIR=str(tmp_path / "data"))
    runner = SandboxRunner(settings)
    job_dir = settings.sandbox_jobs_dir / "p1-reference-0123456789ab"
    (job_dir / "input").mkdir(parents=True)
    (job_dir / "output").mkdir()
    make_dataset(200, seed=4).to_csv(job_dir / "input" / "reference.csv", index=False)
    _save_current_model(job_dir / "input" / "model")
    (job_dir / "input" / "job.json").write_text(json.dumps(_job("reference", model_dir="model", reference_file="reference.csv")))
    state = runner.submit(JobSubmission(job_id="p1-reference-0123456789ab", project_id=1, requirements="", timeout_seconds=300))
    runner._run(state)
    assert json.loads((job_dir / "output" / "result.json").read_text())["metrics"]["accuracy"] > 0
