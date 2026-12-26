# Stores your OpenRouter API key on the server as a Kubernetes Secret.
# Only the gateway reads it. What you paste is not shown and not saved anywhere
# else. Run it again to replace the key.
#
#   .\infra\set-openrouter-key.ps1

$ErrorActionPreference = "Stop"

$secure = Read-Host "Paste your OpenRouter key and press Enter (nothing will show)" -AsSecureString
$key = (New-Object System.Net.NetworkCredential("", $secure)).Password.Trim()
if ($key -notmatch '^sk-or-[A-Za-z0-9_-]{20,}$') { throw "That does not look like an OpenRouter key. It starts with 'sk-or-'." }

# Through stdin, so the key never appears in a command line.
@"
apiVersion: v1
kind: Secret
metadata: {name: openrouter, namespace: oncall}
stringData: {OPENROUTER_API_KEY: "$key"}
"@ | kubectl apply -f -
if ($LASTEXITCODE -ne 0) { throw "Could not save it. Is the server reachable? Try .\infra\start.ps1 first." }
Write-Host "Saved."
