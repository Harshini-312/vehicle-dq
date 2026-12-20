# Vehicle DQ · customer trip experience

## GitHub Actions pipeline

The project uses GitHub Actions as its orchestration and CI/CD platform. Pull requests run code quality, tests, dependency security, data-contract, DAG, schema, local pipeline, and isolated BigQuery preview checks. Pushes to `main` apply the schema, configure Pub/Sub DLQ handling, and run the production BigQuery pipeline.

Open the repository's **Actions** tab to see named workflow stages and logs. Open the pull request to see the BigQuery preview dataset and pipeline comment. The operations dashboard is [ui/ops_dashboard.py](ui/ops_dashboard.py); it reads BigQuery pipeline metrics and reviewed AI insights.

## Start a local trip session

1. Start Docker Desktop if you also want the Airflow development UI.
2. In PowerShell, from the project directory, activate the project's virtual environment and start Streamlit:

   ```powershell
   Set-Location C:\MTech_dissertation\vehicle-dq
   .\.venv\Scripts\Activate.ps1
   streamlit run ui/app.py
   ```

3. Open the Streamlit URL shown in the terminal (normally `http://localhost:8501`).

The portal uses the publisher mode in `config/app.yaml`. `live` sends one reading per interval to the configured Pub/Sub topic. Set the mode to `local` for offline development; those records append to date-named JSONL files under `data/raw/` instead. This setting is in configuration, not shown to customers.

## Live Pub/Sub → BigQuery flow

The producer publishes JSON trip readings to the configured Pub/Sub topic. Run the pull consumer in a **second PowerShell terminal** to write acknowledged messages to the partitioned raw BigQuery table:

```powershell
Set-Location C:\MTech_dissertation\vehicle-dq
.\.venv\Scripts\Activate.ps1
python -m src.stream
```

The subscriber writes each source event unchanged to `raw_data_v2`, runs a separately trained service-action classifier, and writes the result to `maintenance_predictions`. It acknowledges a Pub/Sub message only after both table writes succeed; failures are returned for retry. Both tables partition on the source event timestamp. Pub/Sub delivery and BigQuery streaming inserts are at-least-once; stable insert IDs are supplied for best-effort duplicate suppression. Model output never gets added to or used to update the raw event row.

## Train the maintenance model

### Demo / integration testing only

Train a deterministic Random Forest artifact on generated examples with explicitly synthetic labels:

```powershell
python -m src.maintenance_model --demo-synthetic
```

This writes `models/maintenance_rf.joblib`, which is ignored by Git. The model records `training_source=synthetic_demo_labels_v1`; the UI warns that this is not validated for real vehicle decisions. The generated labels come from simulated thresholds, so this is a demonstration of the separate supervised-model flow, not genuine learned failure outcomes.

### Real training

For a real maintenance model, build a labelled CSV from historical sensor readings joined to confirmed service/work-order outcomes. It must include every numeric feature in `src/maintenance_model.py` plus `maintenance_action`. Labels must reflect an explicitly defined future outcome window (for example, component service confirmed within the next 30 days), not rule estimates copied from raw telemetry. Then train and save the artifact:

```powershell
python -m src.maintenance_model --training-data data/training/maintenance_labels.csv
```

Do not use the synthetic demo artifact for production or claim its validation score as real predictive accuracy. Evaluate on a vehicle/time-separated holdout and get domain review before operational use.

Before using live mode, configure Google Application Default Credentials and ensure the account has Pub/Sub publish/subscribe permissions plus BigQuery data-editor and job-user permissions. Keep credentials out of the repository. Confirm that the topic/subscription in `config/app.yaml` exist and the dataset is in the configured region.

### BigQuery tables

Run `scripts/create_bigquery_schema.sql` in the BigQuery console or with the `bq` CLI after reviewing its project and dataset values. It creates event-time-partitioned `raw_data_v2`, `clean_data_v2`, and `maintenance_predictions` tables. Existing tables are left untouched. The model prediction table stores event/trip/vehicle IDs, model version and training source, predicted action/component, model score and per-class scores. A downstream quality/cleaning process still needs to populate `clean_data_v2` and the other metric tables.

## Airflow development UI

Airflow is a separate local development service; it is not the trip event consumer. Start it with:

```powershell
docker compose up --build -d
```

Open `http://localhost:8081`. The current DAG is a setup smoke test only, not the continuous Pub/Sub consumer or complete data-quality pipeline. Stop Airflow with `docker compose down`.

## Data-quality, drift, trust and governance pipeline

The repository now includes:

- `src/quality.py`: required-field, range, duplicate and lag validation plus a 0–100 quality score.
- `src/drift.py`: baseline Population Stability Index drift and schema-drift reports in `data/reports/`.
- `src/anomaly.py`: robust IQR-based anomaly scores for each telemetry reading.
- `src/score.py`: weighted composite reliability/trust score.
- `src/pipeline.py`: local or BigQuery batch evaluation and metric persistence.
- `src/governance.py`: structured Cloud Logging and lineage events.
- `dags/pipeline_dag.py`: a daily 02:00 UTC BigQuery evaluation DAG.

### Local execution

From the project directory:

```powershell
.\.venv\Scripts\Activate.ps1
python -m src.pipeline --source local --days 1
python -m pytest -q
```

Local outputs are written to:

- `data/processed/clean-*.jsonl`
- `data/processed/dq_metrics.jsonl`
- `data/processed/drift_metrics.jsonl`
- `data/processed/anom_metrics.jsonl`
- `data/processed/trust_scores.jsonl`
- `data/reports/drift-*.json`

To establish a real baseline, replace the empty `data/base.csv` with representative historical sensor data. Keep at least one representative file for each supported numeric field.

### GCP execution

1. Authenticate and configure the project:

```powershell
gcloud auth application-default login
gcloud config set project h20011994
```

2. Execute the BigQuery schema script in the console or CLI:

```powershell
bq query --use_legacy_sql=false --location=asia-south1 --file=scripts/create_bigquery_schema.sql
```

3. Run the pipeline once before scheduling:

```powershell
python -m src.pipeline --source bigquery --days 1
```

4. Start Docker/Airflow:

```powershell
docker compose up --build -d
```

Open `http://localhost:8081`, enable `vehicle_dq_daily_evaluation`, and trigger it manually for verification. It runs automatically every day at 02:00 UTC and writes to `raw_data_v2`, `clean_data_v2`, `dq_metrics`, `drift_metrics`, `anom_metrics`, and `trust_scores`.

### Observability and Dataplex

The pipeline creates structured lineage events for source assets and downstream reports/BigQuery metrics. Cloud Logging receives these events automatically when Application Default Credentials and the project are available. Configure the Dataplex lake and raw/curated zones as in the setup commands, then register or attach the GCS bucket and BigQuery dataset/assets to the lake in the Google Cloud console. Dataplex lineage for the Pub/Sub-to-BigQuery subscriber is visible when Dataplex/Dataplex Universal Catalog lineage collection is enabled for the project and IAM is granted; the application logs an explicit source-to-sink lineage event as a fail-safe audit trail.

Recommended Cloud Logging fields:

- `run_id`
- `operation`
- `status`
- `source`
- `assets`
- `details`

### Git/deployment behavior

The same repository can be deployed to a VM, Airflow worker or CI/CD runner. A deployment process should:

1. Clone the repository and install `requirements.txt`.
2. Supply ADC or a workload identity, never commit credentials.
3. Mount `config/app.yaml` and runtime secrets as deployment configuration.
4. Run the BigQuery schema migration once per environment.
5. Start the Streamlit service and Pub/Sub subscriber.
6. Deploy Airflow/Docker and enable the daily DAG.

Daily scenario:

- The UI publishes telemetry to Pub/Sub at three-second intervals during an active trip.
- The subscriber validates the event, writes immutable telemetry to `raw_data_v2`, writes model output to `maintenance_predictions`, and acknowledges only after both writes succeed.
- At 02:00 UTC, Airflow reads the preceding day from BigQuery.
- Quality, drift and anomaly stages run; reports are saved and metrics are inserted.
- A vehicle-level trust score is persisted to `trust_scores` and the Streamlit portal displays the latest value.
- Cloud Logging records pipeline status and lineage events, while Dataplex provides configured GCP asset and lineage visibility.

An unavailable BigQuery sink should cause the DAG task to retry. It must not silently mark a failed evaluation as successful.

## Complete execution guide

### 1. Local development

```powershell
Set-Location C:\MTech_dissertation\vehicle-dq
& .\.venv\Scripts\python.exe -m pytest -q
& .\.venv\Scripts\python.exe -m src.maintenance_model --demo-synthetic
& .\.venv\Scripts\python.exe -m src.pipeline --source local --days 1
```

Create local smoke data when `data/raw` has no readings for the current date:

```powershell
& .\.venv\Scripts\python.exe -c "from src.producer import generate_batch,write_local_events; print(write_local_events(generate_batch(['VEH-101','VEH-102'],'City Commute',40,'full-pipeline-smoke')))"

& .\.venv\Scripts\python.exe -m src.pipeline --source local --days 1
```

Expected local outputs:

- `data/processed/clean-*.jsonl`
- `data/processed/dq_metrics.jsonl`
- `data/processed/drift_metrics.jsonl`
- `data/processed/anom_metrics.jsonl`
- `data/processed/trust_scores.jsonl`
- `data/reports/drift-*.json`

### 2. GCP resources

Authenticate:

```powershell
gcloud auth login
gcloud auth application-default login
gcloud config set project h20011994
```

Configure least-privilege identities and Secret Manager:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_gcp_security.ps1
```

Configure the dead-letter topic:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_pubsub_dlq.ps1
```

Configure Dataplex and monitoring guidance:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_dataplex.ps1
powershell -ExecutionPolicy Bypass -File scripts\setup_monitoring.ps1
```

Apply the BigQuery schema:

```powershell
Get-Content scripts\create_bigquery_schema.sql -Raw | bq query --use_legacy_sql=false --location=asia-south1
```

For Cloud production, create Secret Manager versions for the UI password and project settings rather than storing plaintext in deployment files.

### 3. Live streaming

Terminal 1:

```powershell
Set-Location C:\MTech_dissertation\vehicle-dq
& .\.venv\Scripts\python.exe -m src.stream
```

Terminal 2:

```powershell
Set-Location C:\MTech_dissertation\vehicle-dq
& .\.venv\Scripts\python.exe -m streamlit run ui/app.py
```

Set `VEHICLE_DQ_PASSWORD` before starting Streamlit to enable the demo password gate:

```powershell
$env:VEHICLE_DQ_PASSWORD = "a-strong-demo-password"
```

For deployed GCP applications, use Identity-Aware Proxy in front of the service instead of treating a shared password as the only authentication mechanism.

### 4. Verify streaming

```powershell
bq query --use_legacy_sql=false --location=asia-south1 "SELECT COUNT(*) AS raw_count FROM `h20011994.veh_dq.raw_data_v2`"
bq query --use_legacy_sql=false --location=asia-south1 "SELECT COUNT(*) AS prediction_count FROM `h20011994.veh_dq.maintenance_predictions`"
gcloud pubsub subscriptions describe veh-sub --project=h20011994
```

The table name in the prediction verification must use `h20011994` (one zero sequence after h):

```sql
SELECT * FROM `h20011994.veh_dq.maintenance_predictions`
ORDER BY timestamp DESC LIMIT 20;
```

### 5. Run the BigQuery batch pipeline

```powershell
& .\.venv\Scripts\python.exe -m src.pipeline --source bigquery --days 1
```

This will populate:

- `clean_data_v2`
- `dq_metrics`
- `drift_metrics`
- `anom_metrics`
- `trust_scores`

Verify:

```sql
SELECT * FROM `h20011994.veh_dq.dq_metrics` ORDER BY timestamp DESC LIMIT 10;
SELECT * FROM `h20011994.veh_dq.drift_metrics` ORDER BY timestamp DESC LIMIT 10;
SELECT * FROM `h20011994.veh_dq.anom_metrics` ORDER BY timestamp DESC LIMIT 10;
SELECT * FROM `h20011994.veh_dq.trust_scores` ORDER BY timestamp DESC LIMIT 10;
```

### 6. Run Airflow

```powershell
docker compose up --build -d
```

Open `http://localhost:8081`, enable `vehicle_dq_daily_evaluation`, and trigger it manually before relying on the 02:00 UTC schedule.

Stop the environment:

```powershell
docker compose down
```

### 7. AI and model limitations

The bundled Random Forest is trained on generated synthetic labels. It is not validated for real vehicle decisions. Before production use:

1. Replace the demo labels with confirmed maintenance work-order outcomes.
2. Define future 30-, 60-, or 90-day outcome windows.
3. Use vehicle/time-separated validation.
4. Report accuracy, macro-F1, precision, recall, ROC-AUC or PR-AUC.
5. Add SHAP or equivalent explanation validation.
6. Register the approved model in `model_registry`.

The Isolation Forest is a per-batch demonstration model. It is suitable for prototype anomaly detection but should be replaced or retrained with real historical baseline data before operational use.

## Automated pipeline status

Pull requests run isolated BigQuery preview pipelines. Merge into `main` runs the production pipeline and optional Composer DAG trigger.

## Automatic GitHub execution

A pull request should only validate the code. The merge to `main` should deploy and run the pipeline.

### Pull request behavior

Every branch pull request runs:

1. Python dependency installation
2. `pytest`
3. Local pipeline smoke test
4. Creation of isolated dataset `veh_dq_pr_<PR-number>`
5. 40 synthetic smoke readings
6. Data-quality, cleaning, drift, Isolation Forest anomaly and trust execution
7. Optional Cloud Composer DAG trigger with the preview dataset parameter
8. A PR comment identifying the preview resources

The PR does not modify `veh_dq` production tables. Closing or merging the PR deletes the preview dataset.

### Merge-to-main behavior

After a merge or direct push to `main`, GitHub Actions will:

1. Authenticate to GCP using Workload Identity Federation
2. Apply `scripts/create_bigquery_schema.sql`
3. Configure the Pub/Sub dead-letter policy
4. Run `python -m src.pipeline --source bigquery --days 1`
5. Trigger `vehicle_dq_daily_evaluation` in Cloud Composer when Composer variables are configured

### Configure GitHub security values

Run locally:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_github_wif.ps1
```

Copy the printed provider and service account values into GitHub repository secrets:

- `GCP_WORKLOAD_IDENTITY_PROVIDER`
- `GCP_SERVICE_ACCOUNT`

Configure repository variables if Cloud Composer is used:

- `COMPOSER_ENV`: Composer environment name
- `COMPOSER_LOCATION`: Composer region, for example `asia-south1`

The workflow does not require a downloaded GCP JSON key.

### Cloud Composer trigger behavior

When the merge workflow runs:

```text
GitHub merge to main
  -> validate tests
  -> authenticate via Workload Identity
  -> apply BigQuery schema
  -> run quality/drift/anomaly/trust batch
  -> trigger vehicle_dq_daily_evaluation DAG
```

If Composer variables are not configured, GitHub Actions will still run the BigQuery pipeline. It will skip only the explicit DAG trigger step.

For Cloud Composer deployment, add the repository `dags/` and `src/` directories to the Composer environment and ensure the same `config/app.yaml` and dependency requirements are available to its workers.

### Local Docker alternative

GitHub Actions cannot trigger a laptop-hosted Docker/Airflow instance unless the laptop is reachable and securely authorized. For a local dissertation demo, continue to run:

```powershell
docker compose up --build -d
```

and enable/trigger `vehicle_dq_daily_evaluation` in the local Airflow UI.

## No-GCP-cost completion and evidence

These components run entirely on the local workstation or GitHub-hosted runners:

- Synthetic telemetry generation
- Local Pub/Sub-free JSONL storage
- Quality, cleaning and range validation
- PSI/schema drift reports
- Isolation Forest anomaly smoke tests
- Composite trust scoring
- Local threshold alert reports
- Model artifact SHA-256 provenance registry
- Docker/Airflow task execution
- Unit, contract and workflow validation
- Dissertation evidence summary generation

Generate local evidence:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q
& .\.venv\Scripts\python.exe -m src.maintenance_model --demo-synthetic
& .\.venv\Scripts\python.exe -m src.pipeline --source local --days 1
& .\.venv\Scripts\python.exe scripts\generate_evidence_report.py
```

Local evidence is saved under:

- `data/model_registry.jsonl`
- `data/reports/drift-*.json`
- `data/reports/alerts-*.json`
- `data/reports/evidence-summary.json`
- `data/processed/`

Set local Airflow credentials using a `.env` file or shell variables:

```powershell
$env:AIRFLOW_ADMIN_USERNAME = "admin"
$env:AIRFLOW_ADMIN_PASSWORD = "choose-a-local-password"
docker compose up --build -d
```

Airflow remains bound to `127.0.0.1:8081` and does not require cloud Composer resources. The synthetic maintenance model is not a real-world predictive model.

## Run the complete demonstration from GitHub Actions

Open the repository's **Actions** tab, select **Vehicle DQ Full Demonstration**, and choose **Run workflow**. It executes one sequential chain of named stages:

1. Validate code and run tests.
2. Train the synthetic demo model and run the local quality/drift/anomaly/trust pipeline.
3. Apply the BigQuery schema and verify required Pub/Sub resources.
4. Insert explicitly synthetic telemetry and run the GCP batch pipeline.
5. Generate advisory AI-agent insights.
6. Verify that all expected GCP metric and agent rows exist.

Keep the default AI mode as `rules`; this produces transparent threshold-based recommendations without Vertex AI or local model charges. Download the `vehicle-dq-local-evidence` artifact to retain local reports and metrics from the run.

## Run the local Ollama AI insights agent

Ollama provides the open-source local AI layer. It is optional for the GitHub Actions run and is designed for a local viva demonstration.

```powershell
Set-Location C:\MTech_dissertation\vehicle-dq
docker compose up -d ollama
docker compose exec ollama ollama pull qwen2.5:3b

$env:OLLAMA_BASE_URL = "http://localhost:11434"
$env:OLLAMA_MODEL = "qwen2.5:3b"
gcloud auth application-default login
& .\.venv\Scripts\python.exe -m src.insights_agent --source bigquery --dataset veh_dq --mode ollama
```

Open `http://localhost:11434` is not an application UI; Ollama exposes its API there. Open the existing Streamlit operations dashboard at `http://localhost:8502` to show the resulting metrics and agent record from BigQuery.

The Ollama model is advisory only. It cannot execute GCP commands or change vehicle state, and every stored insight requires human review.

## Local Ollama chat dashboard

The operations dashboard includes an advisory chat assistant powered by a local Ollama model. It uses the latest pipeline metrics and AI insight returned from BigQuery as read-only context; it has no GCP tools and cannot change infrastructure or vehicle state.

```powershell
# Start Docker Desktop, then start Ollama
cd C:\MTech_dissertation\vehicle-dq
docker compose up -d ollama
docker compose exec ollama ollama pull qwen2.5:3b

# Start the dashboard
& .\.venv\Scripts\Activate.ps1
python -m streamlit run ui/ops_dashboard.py
```

Open `http://localhost:8501` and use the **Chat with the Vehicle DQ assistant** panel. The default Ollama endpoint is `http://localhost:11434` and the default model is `qwen2.5:3b`. Override them with `OLLAMA_BASE_URL` and `OLLAMA_MODEL` when needed.
