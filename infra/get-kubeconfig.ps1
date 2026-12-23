# Copies the k3s kubeconfig from the VM to this laptop, so kubectl can connect.
# Run it again after the VM is rebuilt. It asks for your SSH key passphrase.
#
#   .\infra\get-kubeconfig.ps1

param(
    [string]$KeyPath = "$HOME\.ssh\agentops_ed25519",
    [string]$OutFile = "$HOME\.kube\config",
    [string]$User = "azureuser"
)

$ErrorActionPreference = "Stop"

# 1. Ask Terraform for the server's address.
$ip = terraform "-chdir=$PSScriptRoot\terraform" output -raw public_ip
if ($LASTEXITCODE -ne 0 -or -not $ip) { throw "No server address from Terraform. Did 'terraform apply' run?" }

# 2. Read the file over SSH. Only root can read it on the server, so we use sudo.
Write-Host "Connecting to $ip. Type your SSH key passphrase when asked."
$lines = ssh -i $KeyPath -o ConnectTimeout=10 "$User@$ip" "sudo cat /etc/rancher/k3s/k3s.yaml"
if ($LASTEXITCODE -ne 0 -or -not $lines) {
    throw "SSH failed. Check: is the VM started? Did your public IP change (admin_cidrs in terraform.tfvars)?"
}

# 3. The file says 127.0.0.1 (the server itself). Point it at the public IP,
#    and name the connection 'agentops' instead of 'default'.
$config = ($lines -join "`n") + "`n"
$config = $config.Replace("https://127.0.0.1:6443", "https://${ip}:6443")
$config = $config -replace "(?m)(:\s+)default$", '${1}agentops'

# 4. Save it. An existing file is kept as a backup, never lost.
New-Item -ItemType Directory -Force (Split-Path $OutFile) | Out-Null
if (Test-Path $OutFile) {
    $backup = "$OutFile.$(Get-Date -Format yyyyMMdd-HHmmss).bak"
    Copy-Item $OutFile $backup
    Write-Host "Saved your old config as $backup"
}
[IO.File]::WriteAllText($OutFile, $config)   # UTF-8 without BOM
Write-Host "Saved $OutFile. This file is a secret: it gives full control of the cluster."

# 5. Test the connection.
kubectl --kubeconfig $OutFile get nodes
