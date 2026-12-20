"""Train and run a vehicle service-action classifier.

The bundled demo trainer uses generated labels for pipeline integration tests only.
Production training should use a CSV of real sensor readings joined to confirmed
maintenance outcomes, never the rule-based recommendation fields from raw events.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_PATH = PROJECT_ROOT / "models" / "maintenance_rf.joblib"
TARGET_COLUMN = "maintenance_action"
DEMO_SOURCE = "synthetic_demo_labels_v1"

FEATURE_COLUMNS = (
    "speed_kmh",
    "engine_rpm",
    "engine_load_pct",
    "engine_temperature_c",
    "coolant_temperature_c",
    "coolant_level_pct",
    "oil_pressure_kpa",
    "oil_temperature_c",
    "oil_life_pct",
    "battery_voltage_v",
    "throttle_position_pct",
    "brake_pressure_bar",
    "brake_fluid_level_pct",
    "brake_pad_front_mm",
    "brake_pad_rear_mm",
    "tire_pressure_front_left_psi",
    "tire_pressure_front_right_psi",
    "tire_pressure_rear_left_psi",
    "tire_pressure_rear_right_psi",
    "tire_tread_front_left_mm",
    "tire_tread_front_right_mm",
    "tire_tread_rear_left_mm",
    "tire_tread_rear_right_mm",
    "tire_temperature_avg_c",
)

ACTION_COMPONENTS = {
    "No immediate service": "None",
    "Inspect engine and cooling": "Engine / cooling",
    "Schedule oil service": "Engine oil",
    "Inspect brakes": "Brakes",
    "Inspect tyres": "Tyres",
    "Inspect battery": "Battery",
}


def _demo_label(row: dict[str, float]) -> str:
    """Assign a synthetic training label from simulated component-condition rules."""
    risks = {
        "Inspect engine and cooling": max(
            (row["engine_temperature_c"] - 112) / 18,
            (38 - row["coolant_level_pct"]) / 38,
            (185 - row["oil_pressure_kpa"]) / 185,
            0.0,
        ),
        "Schedule oil service": max((30 - row["oil_life_pct"]) / 30, 0.0),
        "Inspect brakes": max(
            (4.0 - min(row["brake_pad_front_mm"], row["brake_pad_rear_mm"])) / 4.0,
            (35 - row["brake_fluid_level_pct"]) / 35,
            0.0,
        ),
        "Inspect tyres": max(
            (3.5 - min(
                row["tire_tread_front_left_mm"],
                row["tire_tread_front_right_mm"],
                row["tire_tread_rear_left_mm"],
                row["tire_tread_rear_right_mm"],
            )) / 3.5,
            max(0.0, 1 - min(
                row["tire_pressure_front_left_psi"],
                row["tire_pressure_front_right_psi"],
                row["tire_pressure_rear_left_psi"],
                row["tire_pressure_rear_right_psi"],
            ) / 29),
            0.0,
        ),
        "Inspect battery": max((12.2 - row["battery_voltage_v"]) / 1.2, 0.0),
    }
    action, risk = max(risks.items(), key=lambda item: item[1])
    return action if risk >= 0.18 else "No immediate service"


def make_synthetic_training_data(
    n_samples: int = 6000, random_state: int = 42
) -> pd.DataFrame:
    """Create explicitly synthetic feature/label rows for a non-production demo."""
    if n_samples < 100:
        raise ValueError("Use at least 100 rows to create the demo training set")
    rng = random.Random(random_state)
    rows: list[dict[str, Any]] = []
    for _ in range(n_samples):
        row: dict[str, float] = {
            "speed_kmh": rng.uniform(0, 140),
            "engine_rpm": rng.uniform(600, 6000),
            "engine_load_pct": rng.uniform(5, 100),
            "engine_temperature_c": rng.uniform(65, 145),
            "coolant_temperature_c": rng.uniform(55, 130),
            "coolant_level_pct": rng.uniform(5, 100),
            "oil_pressure_kpa": rng.uniform(80, 450),
            "oil_temperature_c": rng.uniform(60, 170),
            "oil_life_pct": rng.uniform(0, 100),
            "battery_voltage_v": rng.uniform(10.5, 15.0),
            "throttle_position_pct": rng.uniform(0, 100),
            "brake_pressure_bar": rng.uniform(0, 12),
            "brake_fluid_level_pct": rng.uniform(5, 100),
            "brake_pad_front_mm": rng.uniform(1, 13),
            "brake_pad_rear_mm": rng.uniform(1, 13),
            "tire_pressure_front_left_psi": rng.uniform(20, 42),
            "tire_pressure_front_right_psi": rng.uniform(20, 42),
            "tire_pressure_rear_left_psi": rng.uniform(20, 42),
            "tire_pressure_rear_right_psi": rng.uniform(20, 42),
            "tire_tread_front_left_mm": rng.uniform(1, 9),
            "tire_tread_front_right_mm": rng.uniform(1, 9),
            "tire_tread_rear_left_mm": rng.uniform(1, 9),
            "tire_tread_rear_right_mm": rng.uniform(1, 9),
            "tire_temperature_avg_c": rng.uniform(15, 90),
        }
        row[TARGET_COLUMN] = _demo_label(row)  # type: ignore[assignment]
        rows.append(row)
    return pd.DataFrame(rows)


def _model_version(training_source: str, data: pd.DataFrame) -> str:
    digest = hashlib.sha256(
        pd.util.hash_pandas_object(data, index=True).values.tobytes()
    ).hexdigest()[:12]
    return f"rf-{training_source}-{digest}"


def train_model(
    training_data: pd.DataFrame,
    model_path: Path = DEFAULT_MODEL_PATH,
    training_source: str = "labelled_maintenance_csv",
) -> dict[str, Any]:
    """Train a supervised classifier from labelled examples and save its artifact.

    CSVs must contain all FEATURE_COLUMNS plus maintenance_action, where labels
    are confirmed service actions/outcomes. The synthetic demo trainer is separate.
    """
    required = set(FEATURE_COLUMNS) | {TARGET_COLUMN}
    missing = required - set(training_data.columns)
    if missing:
        raise ValueError(f"Training data is missing columns: {sorted(missing)}")
    usable = training_data.loc[:, [*FEATURE_COLUMNS, TARGET_COLUMN]].copy()
    for feature in FEATURE_COLUMNS:
        usable[feature] = pd.to_numeric(usable[feature], errors="coerce")
    usable = usable.dropna()
    if len(usable) < 100:
        raise ValueError("At least 100 complete labelled rows are required")
    if usable[TARGET_COLUMN].nunique() < 2:
        raise ValueError("Training data must include at least two maintenance_action labels")
    class_counts = usable[TARGET_COLUMN].value_counts()
    if (class_counts < 5).any():
        raise ValueError("Each maintenance_action label must have at least five complete rows")

    x_train, x_test, y_train, y_test = train_test_split(
        usable.loc[:, list(FEATURE_COLUMNS)],
        usable[TARGET_COLUMN].astype(str),
        test_size=0.2,
        random_state=42,
        stratify=usable[TARGET_COLUMN].astype(str),
    )
    model = RandomForestClassifier(
        n_estimators=300,
        min_samples_leaf=2,
        class_weight="balanced_subsample",
        random_state=42,
        n_jobs=-1,
    )
    model.fit(x_train, y_train)
    predictions = model.predict(x_test)
    metrics = {
        "validation_accuracy": float(accuracy_score(y_test, predictions)),
        "validation_macro_f1": float(f1_score(y_test, predictions, average="macro")),
        "validation_rows": int(len(y_test)),
    }
    version = _model_version(training_source, usable)
    artifact = {
        "model": model,
        "feature_columns": list(FEATURE_COLUMNS),
        "model_version": version,
        "training_source": training_source,
        "training_rows": int(len(usable)),
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "validation_metrics": metrics,
    }
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, model_path)
    metadata = {key: value for key, value in artifact.items() if key != "model"}
    from src.model_registry import register_model

    register_model(metadata, model_path)
    return metadata


def train_demo_model(
    n_samples: int = 6000, model_path: Path = DEFAULT_MODEL_PATH
) -> dict[str, Any]:
    """Train a demo-only model on generated features and synthetic labels."""
    data = make_synthetic_training_data(n_samples=n_samples)
    return train_model(data, model_path, training_source=DEMO_SOURCE)


def load_model(model_path: Path = DEFAULT_MODEL_PATH) -> dict[str, Any]:
    """Load a previously trained artifact; never silently invent a model."""
    if not model_path.is_file():
        raise FileNotFoundError(
            f"Trained model not found at {model_path}. Train it with "
            "python -m src.maintenance_model --demo-synthetic, or pass labelled data."
        )
    artifact = joblib.load(model_path)
    if artifact.get("feature_columns") != list(FEATURE_COLUMNS):
        raise ValueError("Saved model feature schema does not match this application")
    return artifact


def predict_maintenance(
    event: dict[str, Any], artifact: dict[str, Any]
) -> dict[str, Any]:
    """Create separate model-output fields without mutating the raw event."""
    missing = set(FEATURE_COLUMNS) - event.keys()
    if missing:
        raise ValueError(f"Raw event is missing model features: {sorted(missing)}")
    frame = pd.DataFrame([{name: event[name] for name in FEATURE_COLUMNS}])
    model = artifact["model"]
    predicted_action = str(model.predict(frame)[0])
    probabilities = model.predict_proba(frame)[0]
    class_scores = {
        str(label): round(float(score), 6)
        for label, score in zip(model.classes_, probabilities, strict=True)
    }
    importances = {
        str(feature): round(float(importance), 6)
        for feature, importance in zip(model.feature_names_in_, model.feature_importances_, strict=True)
    }
    top_features = sorted(importances.items(), key=lambda item: item[1], reverse=True)[:5]
    prediction_id = hashlib.sha256(
        f"{event['event_id']}:{artifact['model_version']}".encode("utf-8")
    ).hexdigest()
    return {
        "prediction_id": prediction_id,
        "event_id": str(event["event_id"]),
        "trip_id": str(event["trip_id"]),
        "vehicle_id": str(event["vehicle_id"]),
        "timestamp": str(event["timestamp"]),
        "model_version": str(artifact["model_version"]),
        "training_source": str(artifact["training_source"]),
        "training_rows": int(artifact["training_rows"]),
        "validation_macro_f1": float(artifact["validation_metrics"]["validation_macro_f1"]),
        "predicted_action": predicted_action,
        "predicted_component": ACTION_COMPONENTS.get(predicted_action, "Other"),
        "model_score": max(class_scores.values()),
        "class_scores_json": json.dumps(class_scores, separators=(",", ":")),
        "feature_importances_json": json.dumps(dict(top_features), separators=(",", ":")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training-data", type=Path, help="CSV containing labelled service outcomes")
    parser.add_argument("--model-path", type=Path, default=DEFAULT_MODEL_PATH)
    parser.add_argument("--demo-synthetic", action="store_true", help="Train using generated demo labels; not production evidence")
    parser.add_argument("--samples", type=int, default=6000, help="Synthetic demo rows")
    args = parser.parse_args()

    if args.demo_synthetic:
        result = train_demo_model(args.samples, args.model_path)
    elif args.training_data:
        data = pd.read_csv(args.training_data)
        result = train_model(data, args.model_path)
    else:
        parser.error("provide --training-data <labelled.csv> or explicitly use --demo-synthetic")
    print(json.dumps(result, indent=2))
    if result["training_source"] == DEMO_SOURCE:
        logging.warning(
            "This artifact is trained on synthetic rule-derived labels for integration testing only. "
            "It is not a validated vehicle-maintenance predictor."
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
