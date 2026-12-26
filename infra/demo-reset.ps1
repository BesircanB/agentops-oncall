# Puts the demo shop back to what is in git, and forgets the open incident.
# Run it before a demo, and wait two minutes so that old alerts can end.
#
#   .\infra\demo-reset.ps1

$ErrorActionPreference = "Stop"

$file = New-TemporaryFile
[IO.File]::WriteAllText($file, '{"operation":{"initiatedBy":{"username":"demo-reset"},"sync":{}}}')
kubectl -n argocd patch application demo --type merge --patch-file $file
Remove-Item $file
if ($LASTEXITCODE -ne 0) { throw "Could not reset it. Is the server reachable? Try .\infra\start.ps1 first." }

kubectl -n oncall exec deploy/bot -- python -c "import os, redis; redis.from_url(os.environ['REDIS_URL']).delete('open:demo')"
Start-Sleep 5
kubectl -n demo rollout status deployment/api --timeout=90s
