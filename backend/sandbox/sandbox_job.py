"""Runs one SentinelML sandbox job inside an isolated container.

Reads /job/input/job.json and writes results to /job/output. Two kinds of job:
  reference  predict the reference data with the uploaded model; measure baseline metrics and feature importance
  train      call the project's train(training_data, target_column, parameters); score the candidate and the
             current model on the same holdout; save the candidate as an MLflow model; predict its new baseline
"""
from __future__ import annotations

import importlib.util
import json
import sys
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List

import numpy as np
import pandas as pd
from metrics import classification_metrics

INPUT_DIR = Path("/job/input")
OUTPUT_DIR = Path("/job/output")
PREDICTION_COLUMN = "sentinel_prediction"
SOURCE_COLUMN = "sentinel_source"
MISSING_CATEGORY = "<missing>"


def read_typed_csv(path: Path, job: Dict[str, Any]) -> pd.DataFrame:
    """Numerical features as float, categorical features and labels as strings (exactly as SentinelML stores them)."""
    categorical = [feature["name"] for feature in job["feature_schema"] if feature["type"] == "categorical"]
    text_columns = categorical + [job["target_column"], SOURCE_COLUMN]
    frame = pd.read_csv(path, dtype={column: str for column in text_columns}, keep_default_na=False, na_values=[""])
    for feature in job["feature_schema"]:
        column = feature["name"]
        if feature["type"] == "numerical":
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype(float)
        else:
            frame[column] = frame[column].fillna(MISSING_CATEGORY).astype(str)
    return frame


def as_label_strings(values: Any) -> List[str]:
    """Predictions as strings; integer-valued floats lose '.0' to match labels."""
    if isinstance(values, pd.DataFrame):
        values = values.iloc[:, 0]
    array = np.asarray(values).ravel()
    labels = []
    for value in array:
        if isinstance(value, (float, np.floating)) and float(value).is_integer():
            value = int(value)
        labels.append(str(value))
    return labels


def permutation_importance(
    predict: Callable[[pd.DataFrame], List[str]], features: pd.DataFrame, labels: List[str], job: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Drop in the primary metric when one feature column is shuffled, averaged over repeats."""
    settings = job["importance"]
    random_generator = np.random.default_rng(job["seed"])
    if len(features) > settings["sample_size"]:
        positions = random_generator.choice(len(features), settings["sample_size"], replace=False)
        features, labels = features.iloc[positions].reset_index(drop=True), [labels[position] for position in positions]
    metric, positive_label = job["primary_metric"], job.get("positive_label")
    baseline_score = classification_metrics(labels, predict(features), positive_label)[metric]
    importances = []
    for feature in job["feature_schema"]:
        drops = []
        for _ in range(settings["repeats"]):
            shuffled = features.copy()
            shuffled[feature["name"]] = random_generator.permutation(shuffled[feature["name"]].values)
            drops.append(baseline_score - classification_metrics(labels, predict(shuffled), positive_label)[metric])
        importances.append({"feature": feature["name"], "importance_mean": float(np.mean(drops)),
                            "importance_std": float(np.std(drops))})
    return sorted(importances, key=lambda importance: importance["importance_mean"], reverse=True)


def load_mlflow_model(model_dir: Path) -> Callable[[pd.DataFrame], List[str]]:
    import mlflow.pyfunc

    model = mlflow.pyfunc.load_model(str(model_dir))
    return lambda features: as_label_strings(model.predict(features))


def feature_columns(job: Dict[str, Any]) -> List[str]:
    return [feature["name"] for feature in job["feature_schema"]]


def run_reference(job: Dict[str, Any]) -> Dict[str, Any]:
    predict = load_mlflow_model(INPUT_DIR / job["model_dir"])
    reference = read_typed_csv(INPUT_DIR / job["reference_file"], job)
    features = reference[feature_columns(job)]
    predictions = predict(features)
    pd.DataFrame({PREDICTION_COLUMN: predictions}).to_csv(OUTPUT_DIR / "predictions.csv", index=False)
    result: Dict[str, Any] = {"metrics": None, "importance": []}
    if job["target_column"] in reference.columns:
        labels = reference[job["target_column"]].tolist()
        result["metrics"] = classification_metrics(labels, predictions, job.get("positive_label"))
        result["importance"] = permutation_importance(predict, features, labels, job)
    return result


def load_training_module(script_path: Path):
    # Registered as "train" so pickled objects that reference classes from the script load again later.
    specification = importlib.util.spec_from_file_location("train", script_path)
    module = importlib.util.module_from_spec(specification)
    sys.modules["train"] = module
    specification.loader.exec_module(module)
    return module


def save_candidate(model: Any, destination: Path, script_path: Path) -> None:
    import mlflow.pyfunc

    if type(model).__module__.startswith("sklearn"):
        import mlflow.sklearn

        # cloudpickle like any other model from the project's own training code (skops would need a reviewed type list).
        mlflow.sklearn.save_model(model, str(destination), serialization_format="cloudpickle", code_paths=[str(script_path)])
        return
    import cloudpickle
    from model_wrapper import TrainedModelWrapper

    pickled_model = Path("/tmp/candidate_model.pkl")
    with open(pickled_model, "wb") as model_file:
        cloudpickle.dump(model, model_file)
    mlflow.pyfunc.save_model(
        str(destination), python_model=TrainedModelWrapper(), artifacts={"model": str(pickled_model)},
        code_paths=[str(script_path), str(Path(__file__).with_name("model_wrapper.py"))],
    )


def run_train(job: Dict[str, Any]) -> Dict[str, Any]:
    script_path = INPUT_DIR / job["script_file"]
    module = load_training_module(script_path)
    if not callable(getattr(module, "train", None)):
        raise RuntimeError("The training script has no callable train(training_data, target_column, parameters)")
    training_data = read_typed_csv(INPUT_DIR / job["training_file"], job)
    candidate_model = module.train(training_data, job["target_column"], dict(job.get("parameters") or {}))
    if not callable(getattr(candidate_model, "predict", None)):
        raise RuntimeError("train() must return a fitted model with a predict(features) method")

    columns = feature_columns(job)
    holdout = read_typed_csv(INPUT_DIR / job["holdout_file"], job)
    holdout_labels = holdout[job["target_column"]].tolist()
    predict_candidate = lambda features: as_label_strings(candidate_model.predict(features))  # noqa: E731
    predict_current = load_mlflow_model(INPUT_DIR / job["current_model_dir"])
    positive_label = job.get("positive_label")
    candidate_metrics = classification_metrics(holdout_labels, predict_candidate(holdout[columns]), positive_label)
    current_metrics = classification_metrics(holdout_labels, predict_current(holdout[columns]), positive_label)

    save_candidate(candidate_model, OUTPUT_DIR / "candidate_model", script_path)
    baseline_rows = read_typed_csv(INPUT_DIR / job["baseline_file"], job)
    pd.DataFrame({PREDICTION_COLUMN: predict_candidate(baseline_rows[columns])}).to_csv(
        OUTPUT_DIR / "baseline_predictions.csv", index=False)
    return {
        "candidate_metrics": candidate_metrics,
        "current_metrics": current_metrics,
        "importance": permutation_importance(predict_candidate, holdout[columns], holdout_labels, job),
    }


def main() -> int:
    try:
        job = json.loads((INPUT_DIR / "job.json").read_text(encoding="utf-8"))
        runners = {"reference": run_reference, "train": run_train}
        if job.get("kind") not in runners:
            raise RuntimeError(f"Unknown job kind {job.get('kind')!r}")
        result = runners[job["kind"]](job)
        (OUTPUT_DIR / "result.json").write_text(json.dumps(result), encoding="utf-8")
        print(f"Sandbox job '{job['kind']}' finished")
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
