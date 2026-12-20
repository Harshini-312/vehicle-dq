import json

from src.alerts import evaluate_alerts
from src.model_registry import artifact_hash, register_model


def test_alert_thresholds(tmp_path):
    result = {
        "quality": {"data_quality_score": 70},
        "drift": {"drift_score": 70},
        "anomaly": {"anomaly_score": 90},
        "trust_score": 60,
    }
    alerts = evaluate_alerts(result)
    assert {alert["code"] for alert in alerts} >= {"low_quality", "high_drift", "low_trust", "high_anomaly"}


def test_model_registry_records_artifact(tmp_path, monkeypatch):
    from src import model_registry

    artifact = tmp_path / "model.joblib"
    artifact.write_bytes(b"demo-model")
    registry = tmp_path / "model_registry.jsonl"
    monkeypatch.setattr(model_registry, "REGISTRY_PATH", registry)

    path = register_model({"model_version": "demo-1", "training_source": "synthetic_demo_labels_v1"}, artifact)

    record = json.loads(path.read_text().strip())
    assert record["artifact_sha256"] == artifact_hash(artifact)
    assert record["status"] == "demo"
