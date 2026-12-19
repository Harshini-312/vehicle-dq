import json

import pandas as pd

from src.anomaly import score_anomalies, score_anomalies_ml
from src.drift import detect_drift, save_drift_report
from src.governance import configure_observability, emit_lineage_event
from src.quality import validate_and_clean
from src.score import calculate_trust_score


def test_quality_drift_anomaly_trust_flow(tmp_path):
    frame = pd.DataFrame([
        {
            "event_id": "e1", "vehicle_id": "VEH-101", "timestamp": "2026-12-15T00:00:00Z",
            "speed_kmh": 40, "engine_rpm": 1800, "engine_temperature_c": 95,
            "oil_life_pct": 60, "brake_health_score": 90, "tire_health_score": 90,
            "vehicle_health_score": 95,
        },
        {
            "event_id": "e2", "vehicle_id": "VEH-101", "timestamp": "2026-12-15T00:00:03Z",
            "speed_kmh": 500, "engine_rpm": 8000, "engine_temperature_c": 180,
            "oil_life_pct": -5, "brake_health_score": 80, "tire_health_score": 80,
            "vehicle_health_score": 85,
        },
    ])

    clean, quality = validate_and_clean(frame)
    drift = detect_drift(frame, clean)
    anomaly, anomaly_summary = score_anomalies(clean)
    trust = calculate_trust_score(
        quality["data_quality_score"], drift["drift_score"], anomaly_summary["anomaly_score"]
    )

    assert 0 <= quality["data_quality_score"] <= 100
    assert 0 <= drift["drift_score"] <= 100
    assert len(anomaly) == 2
    assert 0 <= trust <= 100


def test_drift_report_is_saved(tmp_path):
    baseline = pd.DataFrame({"speed_kmh": [20, 22, 21], "engine_rpm": [1000, 1100, 1050]})
    current = pd.DataFrame({"speed_kmh": [100, 120, 110], "engine_rpm": [1000, 1100, 1050]})
    report = detect_drift(baseline, current)
    path = save_drift_report(report, tmp_path / "drift.json")

    assert path.is_file()
    assert json.loads(path.read_text())["schema_drift"] is False


def test_governance_log_event(tmp_path, caplog):
    logger = configure_observability("")
    emit_lineage_event(
        logger,
        run_id="test-run",
        source="local/raw",
        assets=["local/raw", "data/reports/drift.json"],
        operation="batch_evaluation",
        status="success",
    )
    assert '"event_type": "data_lineage"' in caplog.text or caplog.records


def test_isolation_forest_anomaly_scores_are_bounded():
    frame = pd.DataFrame({
        "speed_kmh": [20, 21, 19, 22, 20, 21, 20, 19, 22, 21, 140],
        "engine_rpm": [1000, 1050, 980, 1100, 1020, 1070, 990, 1000, 1120, 1040, 8000],
        "engine_temperature_c": [90, 91, 89, 92, 90, 91, 89, 90, 92, 91, 150],
    })
    scores, summary = score_anomalies_ml(frame)
    assert len(scores) == len(frame)
    assert scores.between(0, 100).all()
    assert 0 <= summary["anomaly_score"] <= 100
