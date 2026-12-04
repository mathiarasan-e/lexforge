# Deploys LexForge to Google Cloud Run and prints the public *.run.app URL.
#
# Usage:
#   .\deploy.ps1                                   # uses the gcloud default project
#   .\deploy.ps1 -ProjectId my-gcp-project
#   .\deploy.ps1 -ProjectId my-gcp-project -Region us-central1
#   .\deploy.ps1 -GroqSecretName groq-api-key      # preferred: key from Secret Manager
#   .\deploy.ps1 -GroqApiKey $env:GROQ_API_KEY     # quick local use; value is visible to the process
#
# Prerequisites: Google Cloud CLI installed (does not need to be on PATH) and a
# signed-in account with a billing-enabled project.

[CmdletBinding()]
param(
    [string]$ProjectId = $env:GOOGLE_CLOUD_PROJECT,
    [string]$Region = "us-central1",
    [string]$Service = "lexforge",
    [string]$GroqSecretName = "",
    [string]$GroqApiKey = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# --------------------------------------------------------------------------- #
# Resolve the gcloud executable (PATH, then the standard install locations).
# --------------------------------------------------------------------------- #
function Resolve-Gcloud {
    $onPath = Get-Command gcloud -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }

    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"),
        (Join-Path $env:ProgramFiles "Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd")
    )
    if (${env:ProgramFiles(x86)}) {
        $candidates += Join-Path ${env:ProgramFiles(x86)} "Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
    }

    foreach ($path in $candidates) {
        if (Test-Path -LiteralPath $path) { return $path }
    }

    throw "gcloud was not found. Install the Google Cloud CLI, then run 'gcloud auth login'."
}

$script:Gcloud = Resolve-Gcloud

function Invoke-Gcloud {
    param([Parameter(Mandatory)][string[]]$GcloudArgs)

    & $script:Gcloud @GcloudArgs
    if ($LASTEXITCODE -ne 0) {
        throw "gcloud $($GcloudArgs -join ' ') failed with exit code $LASTEXITCODE."
    }
}

function Get-GcloudValue {
    param([Parameter(Mandatory)][string[]]$GcloudArgs)

    $value = (& $script:Gcloud @GcloudArgs 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) {
        throw "gcloud $($GcloudArgs -join ' ') failed with exit code $LASTEXITCODE."
    }
    return $value
}

# --------------------------------------------------------------------------- #
# Preflight: account, project, billing.
# --------------------------------------------------------------------------- #
$account = Get-GcloudValue @("auth", "list", "--filter=status:ACTIVE", "--format=value(account)")
if (-not $account) {
    throw "No active gcloud account. Run: gcloud auth login"
}
Write-Host "Account: $account"

if (-not $ProjectId) {
    $ProjectId = Get-GcloudValue @("config", "get-value", "project")
}
if (-not $ProjectId -or $ProjectId -eq "(unset)") {
    throw "No project selected. Pass -ProjectId or run: gcloud config set project <PROJECT_ID>"
}

$resolvedProject = Get-GcloudValue @("projects", "describe", $ProjectId, "--format=value(projectId)")
Write-Host "Project: $resolvedProject"

$billingEnabled = Get-GcloudValue @("billing", "projects", "describe", $ProjectId, "--format=value(billingEnabled)")
if ($billingEnabled -ne "True") {
    throw ("Project '$ProjectId' does not have billing enabled. " +
        "Enable it at https://console.cloud.google.com/billing/linkedaccount?project=$ProjectId " +
        "Cloud Run cannot deploy without billing.")
}

# --------------------------------------------------------------------------- #
# Deploy.
# --------------------------------------------------------------------------- #
Write-Host "Enabling required APIs (first run can take a minute)..."
Invoke-Gcloud @("services", "enable", "run.googleapis.com", "cloudbuild.googleapis.com",
    "--project", $ProjectId, "--quiet") | Out-Null

$deployArgs = @(
    "run", "deploy", $Service,
    "--source", ".",
    "--project", $ProjectId,
    "--region", $Region,
    "--allow-unauthenticated",
    "--port", "8080",
    "--memory", "512Mi",
    "--cpu", "1",
    "--max-instances", "3",
    "--quiet"
)

if ($GroqSecretName) {
    $deployArgs += @("--set-secrets", "GROQ_API_KEY=${GroqSecretName}:latest")
}
elseif ($GroqApiKey) {
    $deployArgs += @("--set-env-vars", "GROQ_API_KEY=$GroqApiKey")
}

Write-Host "Building and deploying $Service to $Region..."
Invoke-Gcloud $deployArgs

$url = Get-GcloudValue @("run", "services", "describe", $Service,
    "--project", $ProjectId, "--region", $Region, "--format=value(status.url)")

# --------------------------------------------------------------------------- #
# Verify the service responds before printing the link.
# --------------------------------------------------------------------------- #
$health = "$url/api/health"
$healthy = $false
foreach ($attempt in 1..12) {
    try {
        $response = Invoke-WebRequest -Uri $health -UseBasicParsing -TimeoutSec 10
        if ($response.StatusCode -eq 200) { $healthy = $true; break }
    }
    catch {
        Start-Sleep -Seconds 5
    }
}

Write-Host ""
Write-Host "Cloud Run URL: $url"
Write-Host "Health check:  $health"

if ($healthy) {
    Write-Host "Status:        OK"
}
else {
    Write-Warning "The service URL is assigned but /api/health did not return 200 yet. It may still be starting."
}
