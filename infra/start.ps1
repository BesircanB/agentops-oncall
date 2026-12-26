# Run this when you start working, or when you move to another network
# (home, library, phone hotspot). It starts the server and lets your current
# IP address through the firewall.
#
#   .\infra\start.ps1

$ErrorActionPreference = "Stop"
$tf = "$PSScriptRoot\terraform"
$settings = "$tf\terraform.tfvars"

Write-Host "1/3 Starting the server (about a minute if it was off)..."
az vm start -g agentops-rg -n agentops-vm -o none
if ($LASTEXITCODE -ne 0) { throw "Could not start the server. Try 'az login' first." }

Write-Host "2/3 Checking your IP address..."
$ip = (Invoke-RestMethod -TimeoutSec 15 https://ifconfig.me/ip).Trim()
if ($ip -notmatch '^\d{1,3}(\.\d{1,3}){3}$') { throw "Could not find your IPv4 address (got '$ip')." }

$old = [IO.File]::ReadAllText($settings)
$new = $old -replace '(?m)^admin_cidrs[^\r\n]*', "admin_cidrs     = [`"$ip/32`"]"
[IO.File]::WriteAllText($settings, $new)

# -target: change only the firewall here, never anything else.
terraform "-chdir=$tf" apply -input=false -auto-approve -compact-warnings "-target=azurerm_network_security_group.main" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "The firewall update failed. Run 'terraform plan' in infra\terraform to see why." }
Write-Host "    Allowed: $ip"

Write-Host "3/3 Waiting for Kubernetes..."
foreach ($try in 1..12) {
    # 'cmd /c' hides connection errors while the server is still starting.
    cmd /c "kubectl --request-timeout=5s get nodes 2>nul"
    if ($LASTEXITCODE -eq 0) { Write-Host "Ready."; exit 0 }
    Start-Sleep 5
}
throw "The server is on, but Kubernetes did not answer. Wait a minute and run this again."
