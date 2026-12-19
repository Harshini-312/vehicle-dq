param(
    [string]$ProjectId = "h20011994",
    [string]$Region = "asia-south1"
)

$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false

function Require-Command($Name) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command is missing: $Name"
    }
}

Require-Command gcloud
Require-Command bq

$activeAccount = gcloud auth list --filter=status:ACTIVE --format="value(account)"
if (-not $activeAccount) {
    throw "No active gcloud account. Run: gcloud auth login"
}
Write-Host "Authenticated as $activeAccount"

Write-Host "Configuring project $ProjectId..."
gcloud config set project $ProjectId

gcloud services enable logging.googleapis.com monitoring.googleapis.com pubsub.googleapis.com bigquery.googleapis.com secretmanager.googleapis.com --project=$ProjectId

$serviceAccounts = @(
    @{ Name = "veh-publisher"; Description = "Vehicle telemetry publisher" },
    @{ Name = "veh-subscriber"; Description = "Pub/Sub to BigQuery subscriber" },
    @{ Name = "veh-pipeline"; Description = "Airflow quality and drift pipeline" }
)

foreach ($account in $serviceAccounts) {
    $email = "$($account.Name)@$ProjectId.iam.gserviceaccount.com"
    $exists = gcloud iam service-accounts list --project=$ProjectId --filter="email=$email" --format="value(email)"
    if (-not $exists) {
        gcloud iam service-accounts create $account.Name --display-name=$account.Description --project=$ProjectId
    }
}

$publisher = "veh-publisher@$ProjectId.iam.gserviceaccount.com"
$subscriber = "veh-subscriber@$ProjectId.iam.gserviceaccount.com"
$pipeline = "veh-pipeline@$ProjectId.iam.gserviceaccount.com"

gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$publisher" --role="roles/pubsub.publisher"
gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$subscriber" --role="roles/pubsub.subscriber"
gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$subscriber" --role="roles/bigquery.dataEditor"
gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$subscriber" --role="roles/bigquery.jobUser"
gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$pipeline" --role="roles/bigquery.dataEditor"
gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$pipeline" --role="roles/bigquery.jobUser"
gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$pipeline" --role="roles/logging.logWriter"

Write-Host "Creating Secret Manager placeholders if absent..."
foreach ($secret in @("vehicle-dq-ui-password", "vehicle-dq-project-id")) {
    $exists = gcloud secrets list --project=$ProjectId --filter="name:$secret" --format="value(name)"
    if (-not $exists) {
        gcloud secrets create $secret --replication-policy="automatic" --project=$ProjectId
    }
}

Write-Host "Security identities and least-privilege baseline configured."
