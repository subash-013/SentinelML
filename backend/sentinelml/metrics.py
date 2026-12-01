"""Classification metrics and their sampling error.

Standard library and numpy only: this file is also copied into the sandbox image, where the
user's model is evaluated, so SentinelML and the sandbox compute every metric the same way.
"""
from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np

SUPPORTED_METRICS = ("accuracy", "precision", "recall", "f1")
BOOTSTRAP_ROUNDS = 200
NOISE_SIGMAS = 2.0


def _binary_scores(true_labels: np.ndarray, predicted_labels: np.ndarray, positive_label: str) -> Dict[str, float]:
    true_positive = float(np.sum((predicted_labels == positive_label) & (true_labels == positive_label)))
    predicted_positive = float(np.sum(predicted_labels == positive_label))
    actual_positive = float(np.sum(true_labels == positive_label))
    precision = true_positive / predicted_positive if predicted_positive else 0.0
    recall = true_positive / actual_positive if actual_positive else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def classification_metrics(
    true_labels: Sequence[str], predicted_labels: Sequence[str], positive_label: Optional[str] = None
) -> Dict[str, float]:
    """Accuracy plus precision/recall/F1: for `positive_label` when given, otherwise macro-averaged over classes."""
    true_array = np.asarray([str(label) for label in true_labels], dtype=object)
    predicted_array = np.asarray([str(label) for label in predicted_labels], dtype=object)
    if len(true_array) == 0:
        return {name: float("nan") for name in SUPPORTED_METRICS}
    accuracy = float(np.mean(true_array == predicted_array))
    if positive_label is not None:
        return {"accuracy": accuracy, **_binary_scores(true_array, predicted_array, str(positive_label))}
    classes = sorted(set(true_array) | set(predicted_array))
    per_class = [_binary_scores(true_array, predicted_array, label) for label in classes]
    return {
        "accuracy": accuracy,
        **{name: float(np.mean([scores[name] for scores in per_class])) for name in ("precision", "recall", "f1")},
    }


def metric_standard_error(
    true_labels: Sequence[str], predicted_labels: Sequence[str], metric: str, positive_label: Optional[str] = None,
    seed: int = 0,
) -> float:
    """Sampling error of a metric: binomial formula for accuracy, bootstrap for the others."""
    sample_size = len(true_labels)
    if sample_size == 0:
        return float("nan")
    if metric == "accuracy":
        accuracy = classification_metrics(true_labels, predicted_labels)["accuracy"]
        return math.sqrt(max(accuracy * (1 - accuracy), 1e-6) / sample_size)
    true_array = np.asarray([str(label) for label in true_labels], dtype=object)
    predicted_array = np.asarray([str(label) for label in predicted_labels], dtype=object)
    random_generator = np.random.default_rng(seed)
    bootstrap_values = []
    for _ in range(BOOTSTRAP_ROUNDS):
        sample_positions = random_generator.integers(0, sample_size, sample_size)
        scores = classification_metrics(true_array[sample_positions], predicted_array[sample_positions], positive_label)
        bootstrap_values.append(scores[metric])
    return float(np.std(bootstrap_values, ddof=1))
