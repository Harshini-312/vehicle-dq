"""Insert explicitly synthetic telemetry into BigQuery for a pipeline demonstration."""

from __future__ import annotations

import argparse
import uuid
from pathlib import Path
from typing import Any

import yaml

from src.producer import generate_batch

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def insert_demo_events(project_id: str, dataset: str, rows: int = 40) -> dict[str, Any]:
    from google.cloud import bigquery

    if rows < 1 or rows > 1000:
        raise ValueError("Demo row count must be between 1 and 1000")
    config = yaml.safe_load((PROJECT_ROOT / "config" / "app.yaml").read_text(encoding="utf-8")) or {}
    raw_name = str(config.get("bq", {}).get("tables", {}).get("raw", "raw_data_v2"))
    trip_id = f"cloud-build-demo-{uuid.uuid4().hex[:12]}"
    events = generate_batch(["VEH-101", "VEH-102"], "City Commute", rows, trip_id)
    errors = bigquery.Client(project=project_id).insert_rows_json(
        f"{project_id}.{dataset}.{raw_name}",
        events,
        row_ids=[str(event["event_id"]) for event in events],
    )
    if errors:
        raise RuntimeError(f"BigQuery rejected demo telemetry rows: {errors}")
    summary = {"trip_id": trip_id, "rows_inserted": len(events), "synthetic": True}
    print(summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--dataset", default="veh_dq")
    parser.add_argument("--rows", type=int, default=40)
    args = parser.parse_args()
    insert_demo_events(args.project, args.dataset, args.rows)


if __name__ == "__main__":
    main()
