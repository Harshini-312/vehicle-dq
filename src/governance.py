"""Cloud Logging and asset-lineage hooks for local and GCP execution."""

from __future__ import annotations

import json
import logging
import os
from typing import Any


class StructuredLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "event_type"):
            record.event_type = "vehicle_dq"
        return True


def configure_observability(project_id: str = "") -> logging.Logger:
    logger = logging.getLogger("vehicle-dq")
    logger.setLevel(logging.INFO)
    logger.addFilter(StructuredLogFilter())
    if not logger.handlers:
        logger.addHandler(logging.StreamHandler())
    if project_id:
        try:
            from google.cloud import logging as cloud_logging

            client = cloud_logging.Client(project=project_id)
            client.setup_logging(log_level=logging.INFO)
        except Exception:
            logger.warning("Cloud Logging unavailable; using local structured logs")
    return logger


def emit_lineage_event(logger: logging.Logger, *, run_id: str, source: str, assets: list[str], operation: str, status: str, details: dict[str, Any] | None = None) -> None:
    event = {
        "event_type": "data_lineage",
        "run_id": run_id,
        "operation": operation,
        "status": status,
        "source": source,
        "assets": assets,
        "details": details or {},
        "environment": os.getenv("DEPLOYMENT_ENV", "local"),
    }
    logger.info(json.dumps(event))
