"""Continuously consume trip events from Pub/Sub and write raw rows to BigQuery."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import yaml

from src.producer import TELEMETRY_FIELDS
from src.maintenance_model import predict_maintenance
from src.governance import configure_observability, emit_lineage_event

LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = PROJECT_ROOT / "config" / "app.yaml"


def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open(encoding="utf-8") as config_file:
        data = yaml.safe_load(config_file) or {}
    if not isinstance(data, dict):
        raise ValueError("config/app.yaml must contain a YAML mapping")
    return data


def validate_message(payload: dict[str, Any]) -> None:
    """Reject malformed events before acknowledging them from the subscription."""
    missing = set(TELEMETRY_FIELDS) - payload.keys()
    extra = payload.keys() - set(TELEMETRY_FIELDS)
    if missing or extra:
        raise ValueError(
            f"Telemetry schema mismatch; missing={sorted(missing)}, extra={sorted(extra)}"
        )
    for key in ("event_id", "trip_id", "vehicle_id", "timestamp"):
        if not isinstance(payload.get(key), str) or not payload[key]:
            raise ValueError(f"Telemetry field {key!r} must be a non-empty string")


def consume_subscription(
    project_id: str,
    subscription_name: str,
    raw_table_id: str,
    prediction_table_id: str,
    model_artifact: dict[str, Any],
    max_messages: int = 100,
) -> None:
    """Write immutable raw events and model results to separate BigQuery tables."""
    from google.cloud import bigquery, pubsub_v1

    if not all(re.fullmatch(r"[A-Za-z0-9_-]+", value or "") for value in (project_id, subscription_name)):
        raise ValueError("Invalid GCP project or Pub/Sub subscription name")
    table_pattern = r"[A-Za-z0-9_.-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
    if not re.fullmatch(table_pattern, raw_table_id) or not re.fullmatch(table_pattern, prediction_table_id):
        raise ValueError("Invalid BigQuery table identifier")

    subscriber = pubsub_v1.SubscriberClient()
    bq_client = bigquery.Client(project=project_id)
    subscription_path = subscriber.subscription_path(project_id, subscription_name)
    flow_control = pubsub_v1.types.FlowControl(max_messages=max_messages)

    def callback(message: pubsub_v1.subscriber.message.Message) -> None:
        try:
            if message.attributes.get("schema_version") not in (None, "vehicle-telemetry-v1"):
                raise ValueError(f"Unsupported telemetry schema: {message.attributes.get('schema_version')}")
            payload = json.loads(message.data.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Pub/Sub event must be a JSON object")
            validate_message(payload)
            raw_errors = bq_client.insert_rows_json(
                raw_table_id,
                [payload],
                row_ids=[payload["event_id"]],
            )
            if raw_errors:
                raise RuntimeError(f"BigQuery raw insert rejected event: {raw_errors}")
            prediction = predict_maintenance(payload, model_artifact)
            prediction_errors = bq_client.insert_rows_json(
                prediction_table_id,
                [prediction],
                row_ids=[prediction["prediction_id"]],
            )
            if prediction_errors:
                raise RuntimeError(
                    f"BigQuery prediction insert rejected event: {prediction_errors}"
                )
            message.ack()
            LOGGER.info(
                "Stored raw event and separate model prediction event_id=%s vehicle_id=%s trip_id=%s action=%s",
                payload["event_id"],
                payload["vehicle_id"],
                payload["trip_id"],
                prediction["predicted_action"],
            )
            emit_lineage_event(
                LOGGER,
                run_id=str(payload["trip_id"]),
                source=f"pubsub://{project_id}/{subscription_name}",
                assets=[raw_table_id, prediction_table_id],
                operation="pubsub_to_bigquery",
                status="success",
                details={
                    "event_id": str(payload["event_id"]),
                    "vehicle_id": str(payload["vehicle_id"]),
                    "trip_id": str(payload["trip_id"]),
                },
            )
        except Exception:
            LOGGER.exception("Trip reading could not be stored; returning message for retry")
            message.nack()

    LOGGER.info("Listening on Pub/Sub subscription %s", subscription_path)
    LOGGER.info("Writing unchanged raw trip events to BigQuery table %s", raw_table_id)
    LOGGER.info("Writing model outputs separately to BigQuery table %s", prediction_table_id)
    streaming_future = subscriber.subscribe(
        subscription_path,
        callback=callback,
        flow_control=flow_control,
    )
    try:
        streaming_future.result()
    except KeyboardInterrupt:
        streaming_future.cancel()
        streaming_future.result()
    finally:
        subscriber.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = load_config()
    project_id = str(config.get("gcp", {}).get("project_id", ""))
    subscription_name = str(config.get("pubsub", {}).get("sub", ""))
    bq_config = config.get("bq", {})
    table_name = str(bq_config.get("tables", {}).get("raw", ""))
    prediction_table = str(bq_config.get("tables", {}).get("predictions", ""))
    dataset = str(bq_config.get("dataset", ""))
    model_config = config.get("maintenance_model", {})
    model_path_value = model_config.get("artifact_path")
    if not project_id or not subscription_name or not dataset or not table_name or not prediction_table:
        raise ValueError("GCP project, Pub/Sub subscription, raw table, and prediction table are required")
    from src.maintenance_model import DEFAULT_MODEL_PATH, load_model

    model_path = Path(str(model_path_value)) if model_path_value else DEFAULT_MODEL_PATH
    if not model_path.is_absolute():
        model_path = PROJECT_ROOT / model_path
    artifact = load_model(model_path)
    raw_table_id = f"{project_id}.{dataset}.{table_name}"
    prediction_table_id = f"{project_id}.{dataset}.{prediction_table}"
    configure_observability(project_id)
    consume_subscription(
        project_id,
        subscription_name,
        raw_table_id,
        prediction_table_id,
        artifact,
    )


if __name__ == "__main__":
    main()
