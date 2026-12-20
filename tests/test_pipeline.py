"""Tests for the customer trip telemetry contract."""

import json
import random
from copy import deepcopy

import pytest
import pandas as pd

from src.maintenance_model import load_model, predict_maintenance, train_demo_model
from src.producer import DRIVING_PROFILES, TELEMETRY_FIELDS, generate_event
from src.stream import validate_message


@pytest.mark.parametrize("profile", DRIVING_PROFILES)
def test_generated_event_matches_bigquery_contract(profile: str) -> None:
    event = generate_event(
        "VEH-101",
        profile,
        trip_id="trip-test-001",
        rng=random.Random(12),
    )

    assert tuple(event) == TELEMETRY_FIELDS
    assert len(event) == 50
    assert event["vehicle_id"] == "VEH-101"
    assert event["trip_id"] == "trip-test-001"
    assert 0 <= event["vehicle_health_score"] <= 100
    assert event["maintenance_priority"] in {"Low", "Medium", "High"}
    json.dumps(event)
    validate_message(event)


def test_invalid_message_is_rejected() -> None:
    with pytest.raises(ValueError, match="schema mismatch"):
        validate_message({"vehicle_id": "VEH-101"})


def test_cold_idle_profile_stays_stationary() -> None:
    event = generate_event(
        "VEH-101",
        "Cold Start / Idle",
        trip_id="trip-idle",
        rng=random.Random(5),
    )

    assert event["speed_kmh"] == 0
    assert event["gear_position"] in {0, 1}


def test_model_prediction_is_written_separately_and_does_not_mutate_raw(tmp_path, monkeypatch) -> None:
    from src import model_registry

    monkeypatch.setattr(model_registry, "REGISTRY_PATH", tmp_path / "model_registry.jsonl")
    model_path = tmp_path / "model.joblib"
    train_demo_model(n_samples=800, model_path=model_path)
    artifact = load_model(model_path)
    event = generate_event(
        "VEH-101",
        "City Commute",
        trip_id="trip-model-test",
        rng=random.Random(22),
    )
    original_raw = deepcopy(event)

    prediction = predict_maintenance(event, artifact)

    assert event == original_raw
    assert prediction["event_id"] == event["event_id"]
    assert prediction["trip_id"] == event["trip_id"]
    assert prediction["training_source"] == "synthetic_demo_labels_v1"
    assert 0 <= prediction["model_score"] <= 1
    assert json.loads(prediction["class_scores_json"])
    assert json.loads(prediction["feature_importances_json"])


def test_model_training_requires_labeled_target(tmp_path) -> None:
    from src.maintenance_model import train_model

    with pytest.raises(ValueError, match="missing columns"):
        train_model(
            pd.DataFrame({"speed_kmh": [1]}),
            model_path=tmp_path / "model.joblib",
        )
