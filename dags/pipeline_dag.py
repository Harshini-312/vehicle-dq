"""Scheduled vehicle telemetry batch-quality pipeline."""

from datetime import datetime, timedelta
from pathlib import Path

from airflow.decorators import dag, task
from airflow.models.param import Param


@dag(
    dag_id="vehicle_dq_daily_evaluation",
    description="Daily quality, drift, anomaly and trust evaluation",
    schedule="0 2 * * *",
    start_date=datetime(2024, 1, 1),
    catchup=False,
    max_active_runs=1,
    dagrun_timeout=timedelta(hours=2),
    tags=["vehicle-dq", "quality", "drift", "governance"],
    params={
        "dataset": Param("veh_dq", type="string", description="BigQuery dataset to process"),
        "days": Param(1, type="integer", minimum=1, description="Number of recent days"),
    },
)
def vehicle_dq_daily_evaluation():
    @task
    def verify_mounts() -> str:
        root = Path("/opt/airflow")
        required = [root / "dags", root / "src", root / "config", root / "data"]
        missing = [str(path) for path in required if not path.is_dir()]
        if missing:
            raise FileNotFoundError("Missing mounted project paths: " + ", ".join(missing))
        return "mounted"

    @task(retries=3, retry_delay=timedelta(minutes=5))
    def evaluate_source(mount_status: str, dataset: str, days: int) -> dict:
        from src.pipeline import run_pipeline

        if mount_status != "mounted":
            raise RuntimeError("Project mounts were not verified")
        return run_pipeline(source="bigquery", days=int(days), dataset_override=dataset)

    @task
    def verify_outputs(result: dict) -> dict:
        if result.get("status") != "success":
            raise RuntimeError(f"Daily evaluation did not succeed: {result}")
        if result.get("clean_rows", 0) < 1:
            raise RuntimeError("Daily evaluation produced no clean rows")
        print(
            "DQ={quality_score:.2f} drift={drift_score:.2f} "
            "anomaly={anomaly_score:.2f} trust={trust_score:.2f}".format(
                quality_score=result["quality"]["data_quality_score"],
                drift_score=result["drift"]["drift_score"],
                anomaly_score=result["anomaly"]["anomaly_score"],
                trust_score=result["trust_score"],
            )
        )
        return result

    mount_status = verify_mounts()
    evaluation = evaluate_source(
        mount_status,
        dataset="{{ params.dataset }}",
        days="{{ params.days }}",
    )
    verify_outputs(evaluation)


vehicle_dq_daily_evaluation()
