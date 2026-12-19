"""Anomaly scoring for telemetry batches."""

from __future__ import annotations

import pandas as pd
from sklearn.ensemble import IsolationForest


ANOMALY_COLUMNS = (
    "speed_kmh", "engine_rpm", "engine_temperature_c", "coolant_level_pct",
    "oil_pressure_kpa", "oil_life_pct", "battery_voltage_v",
    "brake_fluid_level_pct", "brake_pad_front_mm", "brake_pad_rear_mm",
    "tire_pressure_front_left_psi", "tire_pressure_rear_left_psi",
    "tire_tread_front_left_mm", "tire_tread_rear_left_mm",
)


def score_anomalies_ml(frame: pd.DataFrame, contamination: float = 0.05) -> tuple[pd.Series, dict[str, float | int]]:
    """Train a per-batch Isolation Forest and map anomaly scores to 0-100."""
    if frame.empty:
        return pd.Series(dtype="float64"), {"anomaly_score": 0.0, "anomalies": 0, "model": "IsolationForest"}

    available = [column for column in ANOMALY_COLUMNS if column in frame]
    features = frame[available].apply(pd.to_numeric, errors="coerce").fillna(0.0)
    if features.empty or len(features) < 10:
        fallback_scores, fallback_summary = score_anomalies(frame)
        fallback_summary["model"] = "IQR-fallback"
        return fallback_scores, fallback_summary

    model = IsolationForest(n_estimators=200, contamination=contamination, random_state=42, n_jobs=-1)
    model.fit(features)
    raw = model.decision_function(features)
    low, high = float(raw.min()), float(raw.max())
    normalized = pd.Series(
        100.0 if low == high else (high - raw) / (high - low) * 100.0,
        index=frame.index,
    ).clip(0.0, 100.0)
    summary = {
        "anomaly_score": round(float(normalized.mean()), 4),
        "anomalies": int(normalized.ge(80.0).sum()),
        "model": "IsolationForest",
        "contamination": contamination,
    }
    return normalized, summary


def score_anomalies(frame: pd.DataFrame) -> tuple[pd.Series, dict[str, float | int]]:
    """Use robust median/IQR distances; no anomaly model training is required."""
    if frame.empty:
        return pd.Series(dtype="float64"), {"anomaly_score": 0.0, "anomalies": 0}

    normalized_scores: list[pd.Series] = []
    available = [column for column in ANOMALY_COLUMNS if column in frame]
    for column in available:
        values = pd.to_numeric(frame[column], errors="coerce")
        median = values.median()
        q1 = values.quantile(0.25)
        q3 = values.quantile(0.75)
        iqr = max(float(q3 - q1), 1e-6)
        normalized_scores.append(((values - median).abs() / iqr).clip(upper=10.0).fillna(0.0))

    if not normalized_scores:
        overall = pd.Series(0.0, index=frame.index)
    else:
        average = pd.concat(normalized_scores, axis=1).mean(axis=1)
        overall = (average / 10.0 * 100.0).clip(0.0, 100.0)

    summary = {
        "anomaly_score": round(float(overall.mean()), 4),
        "anomalies": int((overall >= 80.0).sum()),
    }
    return overall, summary
