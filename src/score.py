"""Composite vehicle data reliability/trust scoring."""

from __future__ import annotations


def calculate_trust_score(
    quality_score: float,
    drift_score: float,
    anomaly_score: float,
    weights: dict[str, float] | None = None,
) -> float:
    """Combine quality, drift and anomaly signals into a 0-100 reliability score."""
    weights = weights or {"dq": 0.40, "drift": 0.30, "anom": 0.30}
    total_weight = sum(max(0.0, float(value)) for value in weights.values())
    if total_weight <= 0:
        return 0.0
    normalized = {
        key: max(0.0, float(value)) / total_weight
        for key, value in weights.items()
    }
    trust = (
        max(0.0, min(100.0, quality_score)) * normalized.get("dq", 0.0)
        + max(0.0, min(100.0, drift_score)) * normalized.get("drift", 0.0)
        + max(0.0, min(100.0, 100.0 - anomaly_score)) * normalized.get("anom", 0.0)
    )
    return round(trust, 4)
