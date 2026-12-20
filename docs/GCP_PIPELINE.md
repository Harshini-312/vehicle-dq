# Staged GCP pipeline and operations view

This adds a **Tekton-style staged pipeline** using Google Cloud Build. It is not Tekton: Cloud Build is selected because its run history, named build steps, logs, and outcomes are visible directly in the Google Cloud Console without first operating a GKE cluster. Tekton itself would require a GKE cluster and adds ongoing infrastructure cost.

## Stages shown in Cloud Build

1. `validate-and-test` — compile the source and run unit tests.
2. `provision-gcp-resources` — enable required APIs, create the telemetry bucket/topic/subscription and Dataplex lake/zones when absent, and apply the idempotent BigQuery schema.
3. `insert-demo-telemetry` — insert a clearly synthetic batch into `raw_data_v2`.
4. `evaluate-quality-drift-anomaly-trust` — process BigQuery telemetry and write clean data and metrics.
5. `ai-insights-agent` — read the latest run, create advisory insights, and write `ai_agent_insights`.
6. `verify-bigquery-outputs` — fail the build if expected metric and agent rows are missing.

Cloud Build stops at the first failed stage. Open **Google Cloud Console → Cloud Build → History → build → Build details** to inspect each stage and its logs. The outputs are also visible in **BigQuery → `veh_dq`**.

## One-time setup

1. In Google Cloud Console, select project `h20011994` and enable Cloud Build, BigQuery, Pub/Sub, Cloud Storage, and Vertex AI APIs. Cloud Build is under **APIs & Services → Enabled APIs & services**.
2. Connect `Harshini-312/vehicle-dq` in **Cloud Build → Repositories**. Use the existing GitHub connection if it is already present.
3. Grant the Cloud Build trigger's execution service account:
   - `roles/bigquery.jobUser` on project `h20011994`.
   - `roles/bigquery.dataEditor` on dataset `veh_dq` (and project scope only if dataset-level binding is unavailable).
   - `roles/pubsub.editor` on project `h20011994`.
   - `roles/dataplex.admin` on project `h20011994` for the lake/zone creation stage.
   - `roles/storage.admin` only if this build identity must create the bucket; otherwise pre-create the bucket and grant bucket-scoped access.
   - `roles/serviceusage.serviceUsageAdmin` only if the build is expected to enable APIs. Prefer enabling APIs once as an administrator and omit this role afterward.
   - For Vertex mode only, `roles/aiplatform.user` on the project.
   Keep the build identity separate from broad human/admin identities. Do not put credentials in substitutions or the repository.
4. Create a **manual Cloud Build trigger** for the connected repository:
   - Name: `vehicle-dq-staged-demo`
   - Configuration: repository `cloudbuild.yaml`
   - Trigger type: manual/on-demand
   - Region: `asia-south1` or the region selected for the build trigger
   - Substitutions: leave the checked-in defaults unless intentionally changed

Use a manual trigger for the first demonstration. Do **not** make this resource-provisioning/demo-data pipeline run for every pull request: it writes synthetic data into the configured project dataset and requires project-level provisioning permissions. The existing pull-request validation remains separate and uses its isolated preview dataset.

## Run the staged demonstration

1. In Cloud Build, select `vehicle-dq-staged-demo` and choose **Run**.
2. Wait for all six named steps to succeed. A failed stage blocks later steps.
3. In BigQuery, inspect `raw_data_v2`, `clean_data_v2`, `dq_metrics`, `drift_metrics`, `anom_metrics`, `trust_scores`, and `ai_agent_insights`. Filter metrics by the latest `run_id` from `dq_metrics`.
4. For a dashboard, start the existing virtual environment and run `streamlit run ui/ops_dashboard.py`. Authenticate locally with Application Default Credentials and grant the local identity BigQuery read access. The dashboard reads the GCP tables and links back to Cloud Build history.

The local dashboard is not deployed as a public service by this change. Deploying it to Cloud Run would need a separate reviewed service deployment and IAM configuration.

## AI-agent behavior and cost controls

`_AI_AGENT_MODE=rules` is the default: the read-only agent translates measured metrics into transparent threshold-based recommendations without a model API call. Every entry is marked `human_review_required=true`; the agent has no tools and cannot create/delete resources or change vehicle state.

To enable generative summaries, set `_AI_AGENT_MODE=vertex` on a deliberate manual run. The build identity then needs Vertex AI access and the Vertex AI API must be enabled. This sends aggregate metrics to the configured Vertex model and may incur model charges. The response is stored for review; it is not an autonomous remediation mechanism. Keep `rules` for a no-model-cost demo.

## Scope and limitations

- Resource creation is idempotent for the bucket, Pub/Sub topic/subscription, Dataplex lake/zones, and BigQuery schema. It does not create a GKE cluster, Cloud Composer environment, Cloud Run service, Dataplex asset attachments, or IAM bindings.
- The build inserts simulated telemetry. It does not represent a real vehicle or a verified operational feed.
- The maintenance classifier still uses synthetic demo labels; do not claim real predictive accuracy.
- `data/base.csv` is empty in the checked workspace. Until a representative historical baseline is supplied, drift output is only a prototype comparison and must not be presented as a validated production drift result.
- Creating cloud resources and running Cloud Build/Vertex AI may incur charges. Review billing and clean up resources that are no longer needed.
