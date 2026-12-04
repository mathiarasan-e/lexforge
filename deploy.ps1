# Deploys LexForge to Google Cloud Run and prints the public *.run.app URL.
# Usage:
#   .\deploy.ps1 -ProjectId my-gcp-project -Region us-central1
# Add -GroqApiKey $env:GROQ_API_KEY to expose the AI layer.
param(
    [string]$ProjectId = $env:GOOGLE_CLOUD_PROJECT,
    [string]$Region = "us-central1",
    [string]$Service = "lexforge",
    [string]$GroqApiKey = ""
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command gcloud -ErrorAction SilentlyContinue)) {
    throw "gcloud not found. Install the Google Cloud CLI, then run 'gcloud auth login'."
}

if (-not $ProjectId) {
    $ProjectId = (gcloud config get-value project 2>$null).Trim()
}
if (-not $ProjectId -or $ProjectId -eq "(unset)") {
    throw "No project set. Pass -ProjectId or run 'gcloud config set project <id>'."
}

Write-Host "Enabling required APIs (first run can take a minute)..."
gcloud services enable run.googleapis.com cloudbuild.googleapis.com --project $ProjectId | Out-Null

$deployArgs = @(
    "run", "deploy", $Service,
    "--source", ".",
    "--project", $ProjectId,
    "--region", $Region,
    "--allow-unauthenticated",
    "--port", "8080",
    "--memory", "512Mi",
    "--cpu", "1",
    "--max-instances", "3"
)

if ($GroqApiKey) {
    $deployArgs += @("--set-env-vars", "GROQ_API_KEY=$GroqApiKey")
}

gcloud @deployArgs

$url = (gcloud run services describe $Service --project $ProjectId --region $Region --format "value(status.url)").Trim()
Write-Host ""
Write-Host "Cloud Run URL: $url"
Write-Host "Health check: $url/api/health"
