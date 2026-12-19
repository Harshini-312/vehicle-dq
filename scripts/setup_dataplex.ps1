param(
    [string]$ProjectId = "h20011994",
    [string]$Region = "asia-south1",
    [string]$Lake = "veh-lake",
    [string]$RawZone = "raw-zone",
    [string]$CuratedZone = "clean-zone",
    [string]$Bucket = "veh-dq-raw-h20011994"
)

$ErrorActionPreference = "Stop"
gcloud config set project $ProjectId
gcloud services enable dataplex.googleapis.com --project=$ProjectId

gcloud dataplex lakes describe $Lake --location=$Region --project=$ProjectId 2>$null
if ($LASTEXITCODE -ne 0) {
    gcloud dataplex lakes create $Lake --location=$Region --display-name="Vehicle Telemetry Lake" --project=$ProjectId
}

gcloud dataplex zones describe $RawZone --lake=$Lake --location=$Region --project=$ProjectId 2>$null
if ($LASTEXITCODE -ne 0) {
    gcloud dataplex zones create $RawZone --lake=$Lake --location=$Region --type=RAW --resource-location-type=SINGLE_REGION --project=$ProjectId
}

gcloud dataplex zones describe $CuratedZone --lake=$Lake --location=$Region --project=$ProjectId 2>$null
if ($LASTEXITCODE -ne 0) {
    gcloud dataplex zones create $CuratedZone --lake=$Lake --location=$Region --type=CURATED --resource-location-type=SINGLE_REGION --project=$ProjectId
}

Write-Host "Dataplex lake/zones ready. Attach GCS bucket gs://$Bucket and BigQuery dataset veh_dq in the console."
