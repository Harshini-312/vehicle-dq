param([string]$ProjectId = "h20011994")

$ErrorActionPreference = "Stop"
gcloud config set project $ProjectId
gcloud services enable monitoring.googleapis.com logging.googleapis.com --project=$ProjectId

Write-Host "Create alert policies in Cloud Monitoring for:"
Write-Host "1. Pub/Sub oldest unacknowledged message age"
Write-Host "2. Pub/Sub unacknowledged message count"
Write-Host "3. BigQuery insert or job failures"
Write-Host "4. Airflow task failure logs"
Write-Host "5. Low trust score metrics"
Write-Host "6. High drift score/share"
Write-Host "7. Subscriber process unavailable"
