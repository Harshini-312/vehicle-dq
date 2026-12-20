"""Local threshold evaluation and alert report generation."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def evaluate_alerts(result: dict[str, Any]) -> list[dict[str, Any]]:
    rules_path = PROJECT_ROOT / "config" / "alerts.json"
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    alerts: list[dict[str, Any]] = []

    quality = float(result.get("quality", {}).get("data_quality_score", 100))
    drift = float(result.get("drift", {}).get("drift_score", 100))
    anomaly = float(result.get("anomaly", {}).get("anomaly_score", 0))
    trust = float(result.get("trust_score", 100))

    thresholds = (
        ("low_quality", quality < float(rules["quality_score_min"]), quality),
        ("high_drift", drift < float(rules["drift_score_min"]), drift),
        ("low_trust", trust < float(rules["trust_score_min"]), trust),
        ("high_anomaly", anomaly >= float(rules["anomaly_score_max"]), anomaly),
    )
    for code, triggered, value in thresholds:
        if triggered:
            alerts.append({
                "code": code,
                "message": rules["alerts"][code],
                "value": round(value, 4),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })
    return alerts


def save_alert_report(result: dict[str, Any], path: str | Path | None = None) -> Path:
    alerts = evaluate_alerts(result)
    target = Path(path) if path else PROJECT_ROOT / "data" / "reports" / f"alerts-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"run_id": result.get("run_id"), "alerts": alerts}, indent=2), encoding="utf-8")
    return target
