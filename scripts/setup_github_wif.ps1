param(
    [string]$ProjectId = "h20011994",
    [string]$GitHubRepository = "Harshini-312/vehicle-dq",
    [string]$PoolId = "vehicle-dq-github-pool",
    [string]$ProviderId = "vehicle-dq-github-provider",
    [string]$DeployServiceAccount = "github-actions-deployer"
)

$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false

$activeAccount = gcloud auth list --filter=status:ACTIVE --format="value(account)"
if (-not $activeAccount) {
    throw "No active gcloud account. Run: gcloud auth login"
}
Write-Host "Authenticated as $activeAccount"

gcloud config set project $ProjectId

$projectNumber = gcloud projects describe $ProjectId --format="value(projectNumber)"
$saEmail = "$DeployServiceAccount@$ProjectId.iam.gserviceaccount.com"

foreach ($service in @("iam.googleapis.com", "iamcredentials.googleapis.com", "sts.googleapis.com", "bigquery.googleapis.com", "pubsub.googleapis.com", "composer.googleapis.com")) {
    gcloud services enable $service --project=$ProjectId
}

$poolExists = gcloud iam workload-identity-pools list --location=global --project=$ProjectId --filter="name:$PoolId" --format="value(name)"
if (-not $poolExists) {
    gcloud iam workload-identity-pools create $PoolId --location=global --project=$ProjectId --display-name="Vehicle DQ GitHub Actions"
}

$providerExists = gcloud iam workload-identity-pools providers list --location=global --workload-identity-pool=$PoolId --project=$ProjectId --filter="name:$ProviderId" --format="value(name)"
if (-not $providerExists) {
    gcloud iam workload-identity-pools providers create-oidc $ProviderId `
        --location=global `
        --workload-identity-pool=$PoolId `
        --project=$ProjectId `
        --issuer-uri="https://token.actions.githubusercontent.com" `
        --attribute-mapping="google.subject=assertion.sub,attribute.actor=assertion.actor,attribute.repository=assertion.repository,attribute.ref=assertion.ref" `
        --attribute-condition="attribute.repository=='$GitHubRepository'"
}

$saExists = gcloud iam service-accounts list --project=$ProjectId --filter="email=$saEmail" --format="value(email)"
if (-not $saExists) {
    gcloud iam service-accounts create $DeployServiceAccount --display-name="GitHub Actions Deployer" --project=$ProjectId
}

$principal = "principalSet://iam.googleapis.com/projects/$projectNumber/locations/global/workloadIdentityPools/$PoolId/attribute.repository/$GitHubRepository"
gcloud iam service-accounts add-iam-policy-binding $saEmail --project=$ProjectId --role="roles/iam.workloadIdentityUser" --member=$principal

foreach ($role in @("roles/bigquery.admin", "roles/bigquery.jobUser", "roles/pubsub.admin", "roles/composer.user", "roles/logging.logWriter")) {
    gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$saEmail" --role=$role
}

$providerName = "projects/$projectNumber/locations/global/workloadIdentityPools/$PoolId/providers/$ProviderId"
Write-Host "GCP_WORKLOAD_IDENTITY_PROVIDER=$providerName"
Write-Host "GCP_SERVICE_ACCOUNT=$saEmail"
