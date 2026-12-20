"""Fail a cloud pipeline run unless its BigQuery outputs and agent insight exist."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def verify_outputs(project_id: str, dataset: str) -> dict[str, Any]:
    from google.cloud import bigquery

    config = yaml.safe_load((PROJECT_ROOT / "config" / "app.yaml").read_text(encoding="utf-8")) or {}
    tables = config.get("bq", {}).get("tables", {})
    names = {
        key: str(tables.get(key, default))
        for key, default in {
            "dq": "dq_metrics",
            "drift": "drift_metrics",
            "anom": "anom_metrics",
            "trust": "trust_scores",
            "agent_insights": "ai_agent_insights",
        }.items()
    }
    client = bigquery.Client(project=project_id)
    escaped = {key: f"`{project_id}.{dataset}.{name}`" for key, name in names.items()}
    latest = list(client.query(
        f"SELECT run_id FROM {escaped['dq']} ORDER BY timestamp DESC LIMIT 1"
    ).result())
    if not latest:
        raise RuntimeError("No data-quality metrics were written")
    run_id = str(latest[0]["run_id"])
    checks = {
        key: int(next(client.query(
            f"SELECT COUNT(*) AS n FROM {escaped[key]} WHERE run_id = @run_id",
            job_config=bigquery.QueryJobConfig(
                query_parameters=[bigquery.ScalarQueryParameter("run_id", "STRING", run_id)]
            ),
        ).result())["n"])
        for key in ("dq", "drift", "anom", "trust")
    }
    agent_count = int(next(client.query(
        f"SELECT COUNT(*) AS n FROM {escaped['agent_insights']} WHERE run_id = @run_id",
        job_config=bigquery.QueryJobConfig(
            query_parameters=[bigquery.ScalarQueryParameter("run_id", "STRING", run_id)]
        ),
    ).result())["n"])
    checks["ai_agent_insights"] = agent_count
    missing = [key for key, count in checks.items() if count < 1]
    if missing:
        raise RuntimeError(f"Pipeline output tables are missing rows for {run_id}: {missing}")
    result = {"status": "success", "run_id": run_id, "table_rows": checks}
    print(result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--dataset", default="veh_dq")
    args = parser.parse_args()
    verify_outputs(args.project, args.dataset)


if __name__ == "__main__":
    main()
