"""Baseline/schema drift detection without requiring a paid monitoring dependency."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


NUMERIC_EXCLUDE = {"latitude", "longitude", "odometer_km", "trip_distance_km"}


def _psi(reference: pd.Series, current: pd.Series, buckets: int = 10) -> float:
    reference_values = pd.to_numeric(reference, errors="coerce").dropna()
    current_values = pd.to_numeric(current, errors="coerce").dropna()
    if reference_values.empty or current_values.empty:
        return 0.0
    quantiles = reference_values.quantile(np.linspace(0, 1, buckets + 1)).to_numpy()
    quantiles = np.unique(quantiles)
    if len(quantiles) < 2:
        return 0.0
    ref_counts, _ = np.histogram(reference_values, bins=quantiles)
    cur_counts, _ = np.histogram(current_values, bins=quantiles)
    ref_share = np.maximum(ref_counts / max(ref_counts.sum(), 1), 1e-6)
    cur_share = np.maximum(cur_counts / max(cur_counts.sum(), 1), 1e-6)
    return float(np.sum((cur_share - ref_share) * np.log(cur_share / ref_share)))


def detect_drift(reference: pd.DataFrame, current: pd.DataFrame) -> dict[str, Any]:
    if reference.empty:
        raise ValueError("A non-empty baseline dataset is required")
    ref_columns = set(reference.columns)
    cur_columns = set(current.columns)
    schema_drift = ref_columns != cur_columns
    added = sorted(cur_columns - ref_columns)
    removed = sorted(ref_columns - cur_columns)

    drifted: list[str] = []
    psi_by_column: dict[str, float] = {}
    common = ref_columns & cur_columns
    for column in sorted(common):
        if column not in reference.select_dtypes(include="number").columns:
            continue
        if column in NUMERIC_EXCLUDE:
            continue
        psi = _psi(reference[column], current[column])
        psi_by_column[column] = round(psi, 6)
        if psi >= 0.20:
            drifted.append(column)

    drift_share = len(drifted) / max(len(psi_by_column), 1)
    drift_score = round(max(0.0, min(100.0, 100.0 - (drift_share * 100.0))), 4)
    report = {
        "drifted_columns": drifted,
        "drift_share": round(drift_share, 6),
        "schema_drift": bool(schema_drift),
        "drift_score": drift_score,
        "added_columns": added,
        "removed_columns": removed,
        "psi_by_column": psi_by_column,
    }
    return report


def save_drift_report(report: dict[str, Any], path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return output
