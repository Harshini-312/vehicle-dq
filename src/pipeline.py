"""Daily batch evaluation from local JSONL or BigQuery raw telemetry."""

from __future__ import annotations

import argparse
import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as _pd
import yaml

from src.alerts import save_alert_report
from src.anomaly import score_anomalies_ml
from src.bq import insert_dataframe, query_dataframe
from src.drift import detect_drift, save_drift_report
from src.governance import configure_observability, emit_lineage_event
from src.quality import load_rules, validate_and_clean
from src.score import calculate_trust_score

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_local_frame(days: int = 1) -> _pd.DataFrame:
    raw_dir = PROJECT_ROOT / "data" / "raw"
    frames: list[_pd.DataFrame] = []
    cutoff = datetime.now(timezone.utc).date() - timedelta(days=days - 1)
    for path in sorted(raw_dir.glob("vehicle-trips-*.jsonl")):
        match = re.search(r"(\d{4}-\d{2}-\d{2})\.jsonl$", path.name)
        if not match:
            continue
        try:
            file_date = datetime.strptime(match.group(1), "%Y-%m-%d").date()
        except ValueError:
            continue
        if file_date >= cutoff:
            frames.append(_pd.read_json(path, lines=True))
    return _pd.concat(frames, ignore_index=True) if frames else _pd.DataFrame()


def run_pipeline(*, source: str = "local", days: int = 1, baseline_path: str | None = None, dataset_override: str | None = None, generate_smoke: bool = False) -> dict[str, Any]:
    config_path = PROJECT_ROOT / "config" / "app.yaml"
    with config_path.open(encoding="utf-8") as stream:
        config = yaml.safe_load(stream) or {}
    gcp = config.get("gcp", {})
    project_id = str(gcp.get("project_id", ""))
    dataset = str(
        dataset_override
        or os.getenv("VEHICLE_DQ_BQ_DATASET")
        or config.get("bq", {}).get("dataset", "veh_dq")
    )
    logger = configure_observability(project_id)
    run_id = uuid.uuid4().hex

    if source == "local":
        current = load_local_frame(days)
        source_asset = str(PROJECT_ROOT / "data" / "raw")
    else:
        raw_table = str(config.get("bq", {}).get("tables", {}).get("raw", "raw_data_v2"))
        if generate_smoke:
            from src.producer import generate_batch

            trip_id = f"pr-smoke-{run_id[:12]}"
            smoke_events = generate_batch(["VEH-101", "VEH-102"], "City Commute", 40, trip_id)
            raw_table_id = f"{project_id}.{dataset}.{raw_table}"
            insert_dataframe(project_id, raw_table_id, _pd.DataFrame(smoke_events))
        sql = f"SELECT * FROM `{project_id}.{dataset}.{raw_table}` WHERE timestamp >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {days} DAY)"
        current = query_dataframe(project_id, sql)
        source_asset = f"{project_id}.{dataset}.{raw_table}"

    if current.empty:
        emit_lineage_event(logger, run_id=run_id, source=source_asset, assets=[source_asset], operation="batch_evaluation", status="no_data")
        return {"run_id": run_id, "status": "no_data", "rows": 0}

    baseline_path = baseline_path or str(PROJECT_ROOT / "data" / "base.csv")
    baseline = _pd.read_csv(baseline_path) if Path(baseline_path).is_file() and Path(baseline_path).stat().st_size else current.copy()
    clean, quality = validate_and_clean(current, load_rules())
    drift = detect_drift(baseline, clean)
    anomaly_scores, anomaly_summary = score_anomalies_ml(clean)
    trust_score = calculate_trust_score(
        quality["data_quality_score"], drift["drift_score"], anomaly_summary["anomaly_score"], config.get("weights")
    )

    timestamp = datetime.now(timezone.utc).isoformat()
    report_dir = PROJECT_ROOT / "data" / "reports"
    drift_path = save_drift_report(drift, report_dir / f"drift-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.json")

    dq_row = _pd.DataFrame([{
        "run_id": run_id,
        "timestamp": timestamp,
        "total_rows": quality["total_rows"],
        "null_percentage": quality["null_percentage"],
        "duplicate_percentage": quality["duplicate_percentage"],
        "range_failure_percentage": quality["range_failure_percentage"],
        "data_quality_score": quality["data_quality_score"],
    }])
    drift_row = _pd.DataFrame([{"run_id": run_id, "timestamp": timestamp, "drifted_columns": json.dumps(drift["drifted_columns"]), "drift_share": drift["drift_share"], "schema_drift": drift["schema_drift"], "drift_score": drift["drift_score"]}])

    anomaly_frame = _pd.DataFrame()
    trust_rows = _pd.DataFrame()
    if not clean.empty:
        anomaly_frame = clean[["timestamp", "vehicle_id"]].copy()
        anomaly_frame["run_id"] = run_id
        anomaly_frame["timestamp"] = timestamp
        anomaly_frame["anomaly_score"] = anomaly_scores.to_numpy()
        anomaly_frame["is_anomaly"] = anomaly_scores.ge(80.0).to_numpy()

    vehicles = sorted(clean["vehicle_id"].dropna().astype(str).unique()) if "vehicle_id" in clean else []
    trust_rows = _pd.DataFrame([{
        "run_id": run_id,
        "timestamp": timestamp,
        "vehicle_id": vehicle_id,
        "data_quality_score": quality["data_quality_score"],
        "drift_score": drift["drift_score"],
        "anomaly_score": anomaly_summary["anomaly_score"],
        "trust_score": trust_score,
    } for vehicle_id in vehicles])

    if source == "local":
        output_dir = PROJECT_ROOT / "data" / "processed"
        output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        clean.to_json(output_dir / f"clean-{stamp}.jsonl", orient="records", lines=True, date_format="iso")
        dq_row.to_json(output_dir / "dq_metrics.jsonl", orient="records", lines=True, mode="a")
        drift_row.to_json(output_dir / "drift_metrics.jsonl", orient="records", lines=True, mode="a")
        anomaly_frame.to_json(output_dir / "anom_metrics.jsonl", orient="records", lines=True, mode="a")
        trust_rows.to_json(output_dir / "trust_scores.jsonl", orient="records", lines=True, mode="a")
    else:
        table_names = config.get("bq", {}).get("tables", {})
        clean_table = f"{project_id}.{dataset}.{table_names.get('clean', 'clean_data_v2')}"
        dq_table = f"{project_id}.{dataset}.{table_names.get('dq', 'dq_metrics')}"
        drift_table = f"{project_id}.{dataset}.{table_names.get('drift', 'drift_metrics')}"
        anom_table = f"{project_id}.{dataset}.{table_names.get('anom', 'anom_metrics')}"
        trust_table = f"{project_id}.{dataset}.{table_names.get('trust', 'trust_scores')}"

        insert_dataframe(project_id, clean_table, clean)
        insert_dataframe(project_id, dq_table, dq_row)
        insert_dataframe(project_id, drift_table, drift_row)
        insert_dataframe(project_id, anom_table, anomaly_frame)
        insert_dataframe(project_id, trust_table, trust_rows)

    result = {
        "run_id": run_id,
        "status": "success",
        "rows": int(len(current)),
        "clean_rows": int(len(clean)),
        "quality": quality,
        "drift": drift,
        "anomaly": anomaly_summary,
        "trust_score": trust_score,
        "drift_report": str(drift_path),
    }
    alert_path = save_alert_report(result)
    result["alert_report"] = str(alert_path)
    lineage_assets = [source_asset, str(drift_path), str(alert_path)]
    if source == "bigquery":
        lineage_assets.append("BigQuery pipeline metrics")
    emit_lineage_event(logger, run_id=run_id, source=source_asset, assets=lineage_assets, operation="batch_evaluation", status="success", details=result)

    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=("local", "bigquery"), default="local")
    parser.add_argument("--days", type=int, default=1)
    parser.add_argument("--baseline", default=None)
    parser.add_argument("--dataset", default=None, help="BigQuery dataset override, for example veh_dq_pr_123")
    parser.add_argument("--generate-smoke", action="store_true", help="Insert 40 synthetic readings before BigQuery evaluation")
    args = parser.parse_args()
    print(json.dumps(run_pipeline(source=args.source, days=args.days, baseline_path=args.baseline, dataset_override=args.dataset, generate_smoke=args.generate_smoke), indent=2, default=str))


if __name__ == "__main__":
    main()
