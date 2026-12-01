"""Statistical drift detection: KS test, Chi-square, PSI and Jensen-Shannon divergence.

A feature is flagged as *drifted* when its drift is both material (PSI >= psi
threshold) and statistically significant (KS p-value for numerical features,
Chi-square p-value for categorical ones, below the p-value threshold). Requiring
both keeps false alarms low on small batches where PSI alone is noisy.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
from scipy import stats
from scipy.spatial.distance import jensenshannon

PROPORTION_FLOOR = 1e-4
OTHER_CATEGORY = "Other"
DENSITY_GRID_POINTS = 80
MAX_REFERENCE_ROWS = 20000
MAX_DENSITY_REFERENCE_ROWS = 3000
REFERENCE_DENSITY_CACHE_SIZE = 16


def psi_from_proportions(reference_proportions: np.ndarray, current_proportions: np.ndarray) -> float:
    """PSI = sum((actual% - expected%) * ln(actual% / expected%))."""
    reference = np.clip(np.asarray(reference_proportions, dtype=float), PROPORTION_FLOOR, None)
    current = np.clip(np.asarray(current_proportions, dtype=float), PROPORTION_FLOOR, None)
    reference, current = reference / reference.sum(), current / current.sum()
    return float(np.sum((current - reference) * np.log(current / reference)))


def js_from_proportions(reference_proportions: np.ndarray, current_proportions: np.ndarray) -> float:
    """Jensen-Shannon divergence in [0, 1] (base-2 logarithm)."""
    reference = np.asarray(reference_proportions, dtype=float)
    current = np.asarray(current_proportions, dtype=float)
    divergence = jensenshannon(reference / reference.sum(), current / current.sum(), base=2) ** 2
    return float(0.0 if np.isnan(divergence) else divergence)


def _gaussian_density(values: np.ndarray, grid: np.ndarray) -> np.ndarray:
    values = values[np.isfinite(values)]
    if len(values) == 0:
        return np.zeros_like(grid)
    spread = float(grid[-1] - grid[0]) or 1.0
    narrow_bandwidth = spread / 40
    if len(values) < 2 or np.std(values) < 1e-9:
        return stats.norm.pdf(grid, loc=float(np.mean(values)), scale=narrow_bandwidth)
    try:
        return stats.gaussian_kde(values)(grid)
    except (np.linalg.LinAlgError, ValueError):
        # Singular covariance: fall back to a narrow bell around the mean.
        return stats.norm.pdf(grid, loc=float(np.mean(values)), scale=narrow_bandwidth)


def _summary_statistics(values: np.ndarray) -> Dict[str, float]:
    if len(values) == 0:
        missing = float("nan")  # stored as null; the dashboard renders it as an em dash
        return {"mean": missing, "median": missing, "std": missing, "min": missing, "max": missing}
    return {
        "mean": float(np.mean(values)),
        "median": float(np.median(values)),
        "std": float(np.std(values, ddof=1)) if len(values) > 1 else 0.0,
        "min": float(np.min(values)),
        "max": float(np.max(values)),
    }


def _numeric_values(series: pd.Series) -> np.ndarray:
    return pd.to_numeric(series, errors="coerce").dropna().to_numpy(dtype=float)


class NumericalReference:
    """Reference distribution of one numerical feature."""

    def __init__(self, reference_values: pd.Series, bin_count: int = 10, seed: int = 42):
        values = _numeric_values(reference_values)
        if len(values) > MAX_REFERENCE_ROWS:
            values = np.random.default_rng(seed).choice(values, size=MAX_REFERENCE_ROWS, replace=False)
        self.values = values
        quantile_edges = np.quantile(values, np.linspace(0, 1, bin_count + 1)[1:-1])
        self.bin_edges = np.unique(quantile_edges)
        self.proportions = self._bin_proportions(values)
        self.mean = float(np.mean(values))
        self.lower_display_bound = float(np.quantile(values, 0.005))
        self.upper_display_bound = float(np.quantile(values, 0.995))
        self.summary = _summary_statistics(values)
        self._reference_density_cache: Dict[tuple, List[float]] = {}

    def _bin_proportions(self, values: np.ndarray) -> np.ndarray:
        bin_indices = np.searchsorted(self.bin_edges, values, side="left")
        counts = np.bincount(bin_indices, minlength=len(self.bin_edges) + 1).astype(float)
        return counts / max(counts.sum(), 1.0)

    def current_proportions(self, current_series: pd.Series) -> np.ndarray:
        current_values = _numeric_values(current_series)
        # A column with no usable values carries no evidence of drift; compare it as "unchanged".
        return self._bin_proportions(current_values) if len(current_values) else self.proportions.copy()

    def ks_pvalue(self, current_series: pd.Series) -> float:
        current_values = _numeric_values(current_series)
        if len(current_values) == 0:
            return 1.0
        return float(stats.ks_2samp(self.values, current_values).pvalue)

    def _reference_density(self, grid: np.ndarray) -> List[float]:
        """The reference curve only depends on the grid; batches inside the reference range reuse it."""
        cache_key = (float(grid[0]), float(grid[-1]))
        cached = self._reference_density_cache.get(cache_key)
        if cached is None:
            cached = [float(density) for density in _gaussian_density(self.values[:MAX_DENSITY_REFERENCE_ROWS], grid)]
            if len(self._reference_density_cache) >= REFERENCE_DENSITY_CACHE_SIZE:
                self._reference_density_cache.pop(next(iter(self._reference_density_cache)))
            self._reference_density_cache[cache_key] = cached
        return cached

    def distribution(self, current_series: pd.Series) -> Dict[str, Any]:
        current_values = _numeric_values(current_series)
        lower, upper = self.lower_display_bound, self.upper_display_bound
        if len(current_values):
            lower, upper = min(lower, float(current_values.min())), max(upper, float(current_values.max()))
        if upper <= lower:
            upper = lower + 1.0
        grid = np.linspace(lower, upper, DENSITY_GRID_POINTS)
        return {
            "type": "numerical",
            "grid": [round(float(point), 6) for point in grid],
            "reference": self._reference_density(grid),
            "current": [float(density) for density in _gaussian_density(current_values, grid)],
            "summary": {"reference": self.summary, "current": _summary_statistics(current_values)},
        }


class CategoricalReference:
    """Reference distribution of one categorical feature (rare categories merged into 'Other')."""

    def __init__(self, reference_values: pd.Series, min_share: float = 0.02):
        labels = reference_values.astype(str)
        shares = labels.value_counts(normalize=True)
        self.categories: List[str] = [category for category, share in shares.items() if share >= min_share]
        self.categories.sort(key=lambda category: -shares[category])
        self.categories.append(OTHER_CATEGORY)
        self.proportions = self._category_proportions(labels)

    def _category_counts(self, values: pd.Series) -> np.ndarray:
        labels = values.astype(str)
        mapped_labels = labels.where(labels.isin(set(self.categories)), OTHER_CATEGORY)
        counts = mapped_labels.value_counts()
        return np.array([float(counts.get(category, 0.0)) for category in self.categories])

    def _category_proportions(self, values: pd.Series) -> np.ndarray:
        counts = self._category_counts(values)
        return counts / max(counts.sum(), 1.0)

    def current_proportions(self, current_series: pd.Series) -> np.ndarray:
        return self._category_proportions(current_series)

    def chi_pvalue(self, current_series: pd.Series) -> float:
        observed_counts = self._category_counts(current_series)
        total = observed_counts.sum()
        if total == 0:
            return 1.0
        expected_proportions = np.clip(self.proportions, PROPORTION_FLOOR, None)
        expected_counts = expected_proportions / expected_proportions.sum() * total
        return float(stats.chisquare(observed_counts, expected_counts).pvalue)

    def distribution(self, current_series: pd.Series) -> Dict[str, Any]:
        current = self.current_proportions(current_series)
        reference = self.proportions
        return {
            "type": "categorical",
            "categories": self.categories,
            "reference_pct": [float(share * 100) for share in reference],
            "current_pct": [float(share * 100) for share in current],
            "change_pct": [float((now - before) * 100) for before, now in zip(reference, current, strict=True)],
        }


def classify_psi(psi: float, threshold: float, warning: float) -> str:
    if psi >= threshold:
        return "severe"
    if psi >= min(warning, threshold):
        return "warning"
    return "stable"


class DriftDetector:
    """Detects drift in production data by comparing it with a reference (training) dataset."""

    def __init__(
        self,
        reference_data: pd.DataFrame,
        threshold_ks: float = 0.05,
        threshold_psi: float = 0.2,
        threshold_chi: Optional[float] = None,
        psi_warning: float = 0.1,
        n_bins: int = 10,
        min_category_share: float = 0.02,
        severe_feature_ratio: float = 0.25,
        feature_names: Optional[Sequence[str]] = None,
    ):
        self.reference_data = reference_data
        self.threshold_ks = threshold_ks
        self.threshold_chi = threshold_ks if threshold_chi is None else threshold_chi
        self.threshold_psi = threshold_psi
        self.psi_warning = psi_warning
        self.severe_feature_ratio = severe_feature_ratio
        self.feature_names = list(feature_names) if feature_names else reference_data.columns.tolist()
        self.references: Dict[str, Any] = {}
        for feature_name in self.feature_names:
            column = reference_data[feature_name]
            if pd.api.types.is_numeric_dtype(column):
                self.references[feature_name] = NumericalReference(column, bin_count=n_bins)
            else:
                self.references[feature_name] = CategoricalReference(column, min_share=min_category_share)

    def is_numerical(self, feature_name: str) -> bool:
        return isinstance(self.references[feature_name], NumericalReference)

    def ks_test(self, feature_name: str, current_data: pd.DataFrame) -> float:
        """KS p-value for a numerical feature (lower = more drift)."""
        return self.references[feature_name].ks_pvalue(current_data[feature_name])

    def chi_square_test(self, feature_name: str, current_data: pd.DataFrame) -> float:
        """Chi-square p-value for a categorical feature (lower = more drift)."""
        return self.references[feature_name].chi_pvalue(current_data[feature_name])

    def calculate_psi(self, feature_name: str, current_data: pd.DataFrame) -> float:
        """PSI for a single feature (higher = more drift)."""
        reference = self.references[feature_name]
        return psi_from_proportions(reference.proportions, reference.current_proportions(current_data[feature_name]))

    def detect_drift(self, current_data: pd.DataFrame, include_distributions: bool = False) -> Dict[str, Any]:
        if len(current_data) == 0:
            raise ValueError("Cannot detect drift on an empty batch")
        missing_features = [name for name in self.feature_names if name not in current_data.columns]
        if missing_features:
            raise ValueError(f"Current data is missing feature column(s): {', '.join(missing_features)}")

        scores: Dict[str, Dict[str, Any]] = {}
        divergences: List[float] = []
        distributions: Dict[str, Any] = {}
        for feature_name in self.feature_names:
            reference = self.references[feature_name]
            current_column = current_data[feature_name]
            current_proportions = reference.current_proportions(current_column)
            scores[feature_name] = self._score_feature(reference, current_column, current_proportions)
            divergences.append(scores[feature_name]["js_divergence"])
            if include_distributions:
                distributions[feature_name] = reference.distribution(current_column)

        drifted_features = [name for name, score in scores.items() if score["drifted"]]
        feature_count = len(scores)
        drift_share = len(drifted_features) / feature_count if feature_count else 0.0
        result: Dict[str, Any] = {
            "drift_detected": bool(drifted_features),
            "severity": self._severity(len(drifted_features), drift_share),
            "drift_scores": scores,
            "drifted_features": drifted_features,
            "n_features": feature_count,
            "n_drifted": len(drifted_features),
            "drift_share": drift_share,
            "overall_psi": float(np.mean([score["psi"] for score in scores.values()])),
            "js_divergence": float(np.mean(divergences)),
            "n_rows": int(len(current_data)),
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        }
        if include_distributions:
            result["distributions"] = distributions
        return result

    def _score_feature(self, reference: Any, current_column: pd.Series, current_proportions: np.ndarray) -> Dict[str, Any]:
        psi = psi_from_proportions(reference.proportions, current_proportions)
        if isinstance(reference, NumericalReference):
            p_value, threshold = reference.ks_pvalue(current_column), self.threshold_ks
            current_mean = float(pd.to_numeric(current_column, errors="coerce").mean())
            score = {
                "type": "numerical",
                "ks_pvalue": p_value,
                "reference_mean": reference.mean,
                "current_mean": current_mean,
                "mean_shift": current_mean - reference.mean,
            }
        else:
            p_value, threshold = reference.chi_pvalue(current_column), self.threshold_chi
            score = {
                "type": "categorical",
                "ks_pvalue": None,  # KS applies to numerical features only
                "chi_pvalue": p_value,
                "reference_mean": None,
                "current_mean": None,
                "mean_shift": None,
            }
        score.update(
            psi=psi,
            js_divergence=js_from_proportions(reference.proportions, current_proportions),
            p_value=p_value,
            drifted=bool(psi >= self.threshold_psi and p_value < threshold),
            level=classify_psi(psi, self.threshold_psi, self.psi_warning),
        )
        return score

    def _severity(self, drifted_count: int, drift_share: float) -> str:
        if drifted_count == 0:
            return "healthy"
        return "severe" if drift_share >= self.severe_feature_ratio else "warning"


def categorical_drift(
    reference_values: pd.Series,
    current_values: pd.Series,
    threshold_psi: float,
    threshold_p: float,
    psi_warning: float = 0.1,
    min_category_share: float = 0.0,
) -> Dict[str, Any]:
    """Drift of a categorical series (used for model predictions)."""
    reference = CategoricalReference(reference_values, min_share=min_category_share)
    current_proportions = reference.current_proportions(current_values)
    psi = psi_from_proportions(reference.proportions, current_proportions)
    p_value = reference.chi_pvalue(current_values)
    drifted = bool(psi >= threshold_psi and p_value < threshold_p)
    if drifted:
        severity = "severe"
    elif psi >= min(psi_warning, threshold_psi) and p_value < threshold_p:
        severity = "warning"
    else:
        severity = "healthy"
    return {
        "psi": psi,
        "p_value": p_value,
        "js_divergence": js_from_proportions(reference.proportions, current_proportions),
        "drifted": drifted,
        "severity": severity,
        "distribution": reference.distribution(current_values),
    }
