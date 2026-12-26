# Breaks the demo shop on purpose, so the on-call engineer has something to do.
#
#   .\infra\demo-break.ps1            a bad release: the new version can't start
#   .\infra\demo-break.ps1 stopped    someone turned off all copies of the API
#
# To undo it by hand: .\infra\demo-reset.ps1

param([ValidateSet("release", "stopped")][string]$How = "release")
$ErrorActionPreference = "Stop"

if ($How -eq "release") {
    # "Recreate" stops the old version first, so users really notice it.
    $patch = '{"spec":{"strategy":{"type":"Recreate","rollingUpdate":null},"template":{"spec":{"containers":[{"name":"api","image":"ghcr.io/besircanb/demo-api:0.2.0-broken"}]}}}}'
    $file = New-TemporaryFile
    [IO.File]::WriteAllText($file, $patch)
    kubectl -n demo patch deployment api --patch-file $file
    Remove-Item $file
} else {
    kubectl -n demo scale deployment api --replicas=0
}
if ($LASTEXITCODE -ne 0) { throw "Could not break it. Is the server reachable? Try .\infra\start.ps1 first." }
Write-Host "The shop is broken now. Watch http://9.205.27.92 and Telegram: the message takes about a minute."
