param(
    [string]$ProjectId = "h20011994",
    [string]$Subscription = "veh-sub",
    [string]$DeadLetterTopic = "veh-telemetry-dlq",
    [string]$DeadLetterSubscription = "veh-telemetry-dlq-sub"
)

$ErrorActionPreference = "Stop"

gcloud config set project $ProjectId

gcloud pubsub topics describe $DeadLetterTopic --project=$ProjectId 2>$null
if ($LASTEXITCODE -ne 0) {
    gcloud pubsub topics create $DeadLetterTopic --project=$ProjectId
}

gcloud pubsub subscriptions describe $DeadLetterSubscription --project=$ProjectId 2>$null
if ($LASTEXITCODE -ne 0) {
    gcloud pubsub subscriptions create $DeadLetterSubscription --topic=$DeadLetterTopic --ack-deadline=60 --project=$ProjectId
}

$deadLetterPolicy = "deadLetterPolicy={deadLetterTopic=projects/$ProjectId/topics/$DeadLetterTopic,maxDeliveryAttempts=5}"
gcloud pubsub subscriptions update $Subscription --dead-letter-topic="projects/$ProjectId/topics/$DeadLetterTopic" --max-delivery-attempts=5 --project=$ProjectId

Write-Host "DLQ configured: $DeadLetterTopic (max delivery attempts: 5)"
