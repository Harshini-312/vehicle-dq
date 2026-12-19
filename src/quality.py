"""Data-quality validation and cleaning rules."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd


def load_rules(path: str | Path | None = None) -> dict[str, Any]:
    project_root = Path(__file__).resolve().parents[1]
    rules_path = Path(path) if path else project_root / "config" / "rules.json"
    with rules_path.open(encoding="utf-8") as stream:
        rules = json.load(stream)
    if not isinstance(rules, dict):
        raise ValueError("rules.json must contain a JSON object")
    return rules


def validate_and_clean(frame: pd.DataFrame, rules: dict[str, Any] | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Validate required fields, ranges and freshness; return a non-mutating clean copy."""
    rules = rules or load_rules()
    clean = frame.copy()
    total_rows = int(len(clean))

    required = list(rules.get("required_fields", []))
    missing_columns = sorted(set(required) - set(clean.columns))
    missing_counts = {column: int(clean[column].isna().sum()) if column in clean else 1 for column in required}
    missing_total = sum(missing_counts.values())

    duplicates = int(clean.duplicated(subset=["event_id"]).sum()) if "event_id" in clean else total_rows

    range_failures = 0
    failed_ranges: dict[str, int] = {}
    ranges = rules.get("ranges", {})
    for column, bounds in ranges.items():
        if column not in clean:
            continue
        numeric = pd.to_numeric(clean[column], errors="coerce")
        low, high = float(bounds[0]), float(bounds[1])
        failures = int(((numeric < low) | (numeric > high) | numeric.isna()).sum())
        failed_ranges[column] = failures
        range_failures += failures

    lag_failures = 0
    if "timestamp" in clean:
        timestamps = pd.to_datetime(clean["timestamp"], utc=True, errors="coerce")
        lag_failures = int((pd.Timestamp.now(tz="UTC") - timestamps).dt.total_seconds().clip(lower=0).gt(float(rules.get("max_lag_sec", 300))).sum())

    null_percentage = 100 * sum(int(clean[column].isna().sum()) for column in clean.columns) / max(total_rows * max(len(clean.columns), 1), 1)
    duplicate_percentage = 100 * duplicates / max(total_rows, 1)
    range_failure_percentage = 100 * range_failures / max(total_rows * max(len(ranges), 1), 1)

    hard_failures = missing_total + duplicates + range_failures + lag_failures
    data_quality_score = max(0.0, min(100.0, 100.0 - (100.0 * hard_failures / max(total_rows * max(len(required) + len(ranges), 1), 1))))

    if missing_columns:
        clean = clean.drop(columns=[column for column in missing_columns if column in clean], errors="ignore")
    if "event_id" in clean:
        clean = clean.drop_duplicates(subset=["event_id"])
    for column, bounds in ranges.items():
        if column not in clean:
            continue
        numeric = pd.to_numeric(clean[column], errors="coerce")
        clean[column] = numeric.clip(float(bounds[0]), float(bounds[1]))

    metrics = {
        "total_rows": total_rows,
        "null_percentage": round(float(null_percentage), 4),
        "duplicate_percentage": round(float(duplicate_percentage), 4),
        "range_failure_percentage": round(float(range_failure_percentage), 4),
        "lag_failure_count": lag_failures,
        "data_quality_score": round(float(data_quality_score), 4),
        "missing_columns": missing_columns,
        "missing_counts": missing_counts,
        "failed_ranges": failed_ranges,
    }
    return clean, metrics
