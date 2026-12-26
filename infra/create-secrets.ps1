# Creates the database passwords and stores them as Kubernetes Secrets.
# Random, never printed, never in git. Safe to run again: existing passwords
# are kept. Needed once per new cluster.
#
#   .\infra\create-secrets.ps1

param([string]$DataNamespace = "data", [string]$DemoNamespace = "demo")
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

foreach ($ns in $DataNamespace, $DemoNamespace) {
    Invoke-Apply "{apiVersion: v1, kind: Namespace, metadata: {name: $ns}}"
}

$existing = kubectl -n $DataNamespace get secret postgres --ignore-not-found -o "jsonpath={.data.demo-password}"
if ($LASTEXITCODE -ne 0) { throw "Can't read the cluster. Is the server started?" }

if ($existing) {
    Write-Host "Passwords already exist, keeping them."
    $demo = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($existing))
} else {
    $demo = New-Password
    Invoke-Apply @"
apiVersion: v1
kind: Secret
metadata: {name: postgres, namespace: $DataNamespace}
stringData:
  postgres-password: "$(New-Password)"
  demo-password: "$demo"
  agentops-password: "$(New-Password)"
"@
}

# The demo API gets only its own database login, not the admin password.
Invoke-Apply @"
apiVersion: v1
kind: Secret
metadata: {name: demo-db, namespace: $DemoNamespace}
stringData:
  DATABASE_URL: "postgresql://demo:$demo@postgres.$DataNamespace.svc.cluster.local:5432/demo"
"@
