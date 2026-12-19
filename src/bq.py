"""BigQuery persistence helpers for pipeline metrics and clean events."""

from __future__ import annotations

import json
import math

from typing import Any

import numpy as np
import pandas as pd


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, pd.Timedelta):
        return str(value)
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if value is pd.NA:
        return None
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, np.ndarray):
        return [_json_value(item) for item in value.tolist()]
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    return value


def insert_dataframe(project_id: str, table_id: str, frame: pd.DataFrame) -> list[dict[str, Any]]:
    from google.cloud import bigquery

    if frame.empty:
        return []
    client = bigquery.Client(project=project_id)
    payload = [{key: _json_value(value) for key, value in row.items()} for row in frame.to_dict(orient="records")]
    errors = list(client.insert_rows_json(table_id, payload))
    if errors:
        raise RuntimeError(f"BigQuery insert rejected rows in {table_id}: {errors}")
    return errors


def load_table(project_id: str, table_id: str) -> pd.DataFrame:
    from google.cloud import bigquery

    client = bigquery.Client(project=project_id)
    return client.list_rows(table_id).to_dataframe()


def query_dataframe(project_id: str, sql: str) -> pd.DataFrame:
    from google.cloud import bigquery

    client = bigquery.Client(project=project_id)
    return client.query(sql).to_dataframe()


def execute_sql(project_id: str, sql: str) -> None:
    from google.cloud import bigquery

    client = bigquery.Client(project=project_id)
    client.query(sql).result(timeout=300)
