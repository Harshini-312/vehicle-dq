# GitHub Actions GCP pipeline and operations view

GitHub Actions is the orchestration and CI/CD platform. Its two main views are:

- **Pull-request validation:** code quality, tests, security, schema, DAG, local pipeline, and isolated BigQuery preview.
- **Production deployment:** apply BigQuery schema, configure Pub/Sub DLQ, run the batch pipeline, and trigger Composer if configured.

## Pull-request stages

1. `code-quality` — compile source and UI files.
2. `unit-tests` — run the pytest suite.
3. `security-scan` — audit Python dependencies and reject credential-like files.
4. `data-contract` — validate the telemetry contract tests.
5. `dag-validation` — parse and validate the Airflow DAG source.
6. `schema-validation` — confirm all required BigQuery table definitions exist.
7. `local-pipeline-smoke` — generate synthetic telemetry and confirm local execution dependencies.
8. `pr-preview-pipeline` — create an isolated PR dataset, apply the schema, insert synthetic telemetry, and run the quality/drift/anomaly/trust pipeline.

Open **GitHub → Actions** to inspect stage status and logs. Open the pull request to see the preview comment and merged-check results.

## Production stages

A push to `main` runs the production deployment workflow:

1. Authenticate to GCP with Workload Identity Federation.
2. Apply the BigQuery schema.
3. Create/update the Pub/Sub dead-letter topic policy.
4. Run the BigQuery batch evaluation.
5. Trigger the configured Composer DAG when Composer variables are set.

Keep repository secrets limited to `GCP_WORKLOAD_IDENTITY_PROVIDER` and `GCP_SERVICE_ACCOUNT`. Do not store service-account JSON keys or passwords in the repository.

## GCP resource model

- Pub/Sub receives vehicle telemetry and routes failed deliveries to the DLQ topic.
- BigQuery stores raw, clean, prediction, metric, registry, and AI-insight data.
- Airflow evaluates the preceding day on a schedule when Composer or local Docker/Airflow is available.
- Cloud Logging receives structured lineage and pipeline events.
- Dataplex groups raw and clean zones, subject to asset attachment and IAM configuration.
- The maintenance model remains a synthetic demonstration until real labelled outcomes exist.

## Operations dashboard

Run locally with Application Default Credentials:

```powershell
Set-Location C:\MTech_dissertation\vehicle-dq
gcloud auth application-default login
streamlit run ui/ops_dashboard.py --server.port 8502
```

Open `http://localhost:8502`. The dashboard reads BigQuery pipeline metrics and AI insights; it is separate from GitHub Actions but linked from repository documentation.

## Cost controls

- Use `rules` mode for AI insights: no Vertex AI model call.
- Keep PR preview datasets isolated and delete their data/datasets after the PR closes.
- The GitHub Actions hosted runner provides the visible CI/CD stage UI without a GKE or Cloud Build cluster.
- BigQuery, Pub/Sub, Storage, Dataplex, and Composer usage can still incur GCP charges; review Billing Reports and delete resources after demonstration evidence is captured.
