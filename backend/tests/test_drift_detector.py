import numpy as np
import pandas as pd
import pytest
from sentinelml.drift_detector import (
    DriftDetector,
    categorical_drift,
    js_from_proportions,
    psi_from_proportions,
)


@pytest.fixture(scope="module")
def reference():
    random_generator = np.random.default_rng(0)
    row_count = 5000
    return pd.DataFrame(
        {
            "age": random_generator.normal(40, 10, row_count),
            "hours": random_generator.integers(20, 60, row_count).astype(float),
            "color": random_generator.choice(["red", "green", "blue"], row_count, p=[0.5, 0.3, 0.2]),
        }
    )


@pytest.fixture(scope="module")
def detector(reference):
    return DriftDetector(reference, threshold_ks=0.05, threshold_psi=0.2)


def sample_like(reference, row_count, seed):
    random_generator = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "age": random_generator.normal(40, 10, row_count),
            "hours": random_generator.integers(20, 60, row_count).astype(float),
            "color": random_generator.choice(["red", "green", "blue"], row_count, p=[0.5, 0.3, 0.2]),
        }
    )


def test_psi_is_zero_for_identical_distributions():
    proportions = np.array([0.2, 0.3, 0.5])
    assert psi_from_proportions(proportions, proportions) == pytest.approx(0.0, abs=1e-12)


def test_psi_matches_formula():
    expected, actual = np.array([0.5, 0.5]), np.array([0.8, 0.2])
    manual = (0.8 - 0.5) * np.log(0.8 / 0.5) + (0.2 - 0.5) * np.log(0.2 / 0.5)
    assert psi_from_proportions(expected, actual) == pytest.approx(manual)


def test_psi_handles_empty_bins():
    assert np.isfinite(psi_from_proportions(np.array([0.5, 0.5, 0.0]), np.array([0.0, 0.5, 0.5])))


def test_js_divergence_bounds():
    first, second = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    assert js_from_proportions(first, first) == pytest.approx(0.0)
    assert js_from_proportions(first, second) == pytest.approx(1.0)


def test_no_drift_on_same_distribution(detector, reference):
    result = detector.detect_drift(sample_like(reference, 500, seed=1))
    assert not result["drift_detected"]
    assert result["severity"] == "healthy"
    assert result["drifted_features"] == []
    assert result["overall_psi"] < 0.1


def test_numerical_shift_is_detected(detector, reference):
    current = sample_like(reference, 500, seed=2)
    current["age"] += 15
    result = detector.detect_drift(current)
    score = result["drift_scores"]["age"]
    assert score["drifted"] and score["psi"] > 0.2 and score["ks_pvalue"] < 0.05
    assert score["mean_shift"] == pytest.approx(15, abs=2)
    assert result["drifted_features"] == ["age"]
    assert result["drift_detected"]


def test_categorical_shift_uses_chi_square(detector, reference):
    current = sample_like(reference, 500, seed=3)
    current["color"] = np.random.default_rng(3).choice(["red", "green", "blue"], 500, p=[0.1, 0.2, 0.7])
    score = detector.detect_drift(current)["drift_scores"]["color"]
    assert score["type"] == "categorical"
    assert score["drifted"] and score["chi_pvalue"] < 0.05
    assert score["reference_mean"] is None and score["mean_shift"] is None


def test_unseen_category_counts_as_drift(detector, reference):
    current = sample_like(reference, 500, seed=4)
    current["color"] = "purple"
    assert detector.detect_drift(current)["drift_scores"]["color"]["drifted"]


def test_severity_scales_with_share_of_drifted_features(reference):
    detector = DriftDetector(reference, severe_feature_ratio=0.5)
    current = sample_like(reference, 500, seed=5)
    current["age"] += 15
    assert detector.detect_drift(current)["severity"] == "warning"  # 1/3 < 0.5
    current["hours"] += 30
    assert detector.detect_drift(current)["severity"] == "severe"  # 2/3 >= 0.5


def test_single_feature_helpers(detector, reference):
    current = sample_like(reference, 500, seed=6)
    current["age"] += 15
    assert detector.ks_test("age", current) < 0.05
    assert detector.calculate_psi("age", current) > 0.2
    assert detector.chi_square_test("color", current) > 0.001


def test_distributions_payload(detector, reference):
    result = detector.detect_drift(sample_like(reference, 300, seed=7), include_distributions=True)
    numerical, categorical = result["distributions"]["age"], result["distributions"]["color"]
    assert numerical["type"] == "numerical"
    assert len(numerical["grid"]) == len(numerical["reference"]) == len(numerical["current"])
    assert set(numerical["summary"]["current"]) == {"mean", "median", "std", "min", "max"}
    assert categorical["type"] == "categorical"
    assert sum(categorical["reference_pct"]) == pytest.approx(100)
    assert sum(categorical["current_pct"]) == pytest.approx(100)


def test_constant_feature_density_does_not_crash(reference):
    current = sample_like(reference, 200, seed=8)
    current["hours"] = 40.0
    result = DriftDetector(reference).detect_drift(current, include_distributions=True)
    assert np.all(np.isfinite(result["distributions"]["hours"]["current"]))


def test_prediction_drift_helper():
    reference_predictions = pd.Series(["<=50K"] * 760 + [">50K"] * 240)
    same_predictions = pd.Series(["<=50K"] * 76 + [">50K"] * 24)
    shifted_predictions = pd.Series(["<=50K"] * 40 + [">50K"] * 60)
    assert not categorical_drift(reference_predictions, same_predictions, 0.2, 0.05)["drifted"]
    outcome = categorical_drift(reference_predictions, shifted_predictions, 0.2, 0.05)
    assert outcome["drifted"] and outcome["severity"] == "severe" and 0 <= outcome["js_divergence"] <= 1


def test_empty_or_incomplete_batches_raise_clear_errors(detector, reference):
    with pytest.raises(ValueError, match="empty"):
        detector.detect_drift(reference.head(0))
    with pytest.raises(ValueError, match="age"):
        detector.detect_drift(reference.drop(columns=["age"]).head(50))


def test_all_missing_numeric_column_is_not_flagged(detector, reference):
    batch = sample_like(reference, 100, seed=3)
    batch["age"] = np.nan
    result = detector.detect_drift(batch, include_distributions=True)
    assert result["drift_scores"]["age"]["drifted"] is False
    assert result["drift_scores"]["age"]["psi"] == pytest.approx(0.0, abs=1e-9)


def test_reference_density_is_reused_for_batches_inside_the_reference_range(detector, reference):
    numerical = detector.references["age"]
    bounds = (numerical.lower_display_bound, numerical.upper_display_bound)
    first = numerical.distribution(reference["age"].sample(100, random_state=1).clip(*bounds))
    second = numerical.distribution(reference["age"].sample(100, random_state=2).clip(*bounds))
    assert first["reference"] is second["reference"]
