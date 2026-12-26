# Creates the passwords the apps use and stores them as Kubernetes Secrets.
# Random, never printed, never in git. Safe to run again: existing passwords
# are kept. Run it once per new cluster, and again when this file gets a new
# password.
#
#   .\infra\create-secrets.ps1

$ErrorActionPreference = "Stop"

function New-Password {
    $bytes = New-Object byte[] 24
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    -join ($bytes | ForEach-Object { $_.ToString("x2") })
}

function Invoke-Apply([string]$Yaml) {
    # Through stdin, so passwords never appear in a command line.
    $Yaml | kubectl apply -f -
    if ($LASTEXITCODE -ne 0) { throw "kubectl apply failed." }
}

function Set-Secret([string]$Namespace, [string]$Name, [hashtable]$Values) {
    $lines = $Values.GetEnumerator() | ForEach-Object { "  $($_.Key): `"$($_.Value)`"" }
    Invoke-Apply @"
apiVersion: v1
kind: Secret
metadata: {name: $Name, namespace: $Namespace}
stringData:
$($lines -join "`n")
"@
}

# The stored value, or nothing if the Secret does not exist yet.
function Get-SecretValue([string]$Namespace, [string]$Name, [string]$Key) {
    $value = kubectl -n $Namespace get secret $Name --ignore-not-found -o "jsonpath={.data.$($Key.Replace('.', '\.'))}"
    if ($LASTEXITCODE -ne 0) { throw "Can't read the cluster. Is the server started?" }
    if ($value) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($value)) }
}

foreach ($ns in "data", "demo", "oncall", "monitoring") {
    Invoke-Apply "{apiVersion: v1, kind: Namespace, metadata: {name: $ns}}"
}

# Postgres. The demo API gets only its own database login, not the admin one.
$demo = Get-SecretValue data postgres demo-password
if (-not $demo) {
    $demo = New-Password
    Set-Secret data postgres @{
        "postgres-password" = New-Password
        "demo-password"     = $demo
        "agentops-password" = New-Password
    }
}
Set-Secret demo demo-db @{ DATABASE_URL = "postgresql://demo:$demo@postgres.data.svc.cluster.local:5432/demo" }

# RabbitMQ
$queue = Get-SecretValue data rabbitmq oncall-password
if (-not $queue) {
    $queue = New-Password
    Set-Secret data rabbitmq @{ "oncall-password" = $queue }
}
Set-Secret oncall oncall-queue @{ AMQP_URL = "amqp://oncall:$queue@rabbitmq.data.svc.cluster.local:5672/%2F" }

# Redis reads its password from a small config file.
$auth = Get-SecretValue data redis "auth.conf"
if (-not $auth) {
    $auth = "requirepass $(New-Password)"
    Set-Secret data redis @{ "auth.conf" = $auth }
}
$redis = $auth.Trim().Split(" ")[1]
Set-Secret oncall oncall-redis @{ REDIS_URL = "redis://:$redis@redis.data.svc.cluster.local:6379/0" }

# Grafana login (user: admin)
if (-not (Get-SecretValue monitoring grafana "admin-password")) {
    Set-Secret monitoring grafana @{ "admin-password" = New-Password }
}

Write-Host "Done. Existing passwords were kept."
