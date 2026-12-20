"""Generate a local, no-GCP-cost dissertation evidence summary."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def latest(pattern: str) -> list[Path]:
    return sorted(PROJECT_ROOT.glob(pattern), reverse=True)


def main() -> None:
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "project": "AI-Driven Data Quality, Drift Detection and Observability Framework",
        "local_artifacts": {
            "processed_files": len(latest("data/processed/*.jsonl")),
            "drift_reports": len(latest("data/reports/drift-*.json")),
            "alert_reports": len(latest("data/reports/alerts-*.json")),
            "model_artifacts": len(latest("models/*.joblib")),
        },
        "latest_drift_report": str(latest("data/reports/drift-*.json")[0]) if latest("data/reports/drift-*.json") else None,
        "latest_alert_report": str(latest("data/reports/alerts-*.json")[0]) if latest("data/reports/alerts-*.json") else None,
        "model_registry": str(PROJECT_ROOT / "data" / "model_registry.jsonl"),
        "limitations": [
            "Demo maintenance model uses synthetic rule-derived labels.",
            "Isolation Forest is a per-batch demonstration model.",
            "Real Cloud Composer deployment and real labelled validation remain external.",
        ],
    }
    target = PROJECT_ROOT / "data" / "reports" / "evidence-summary.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
