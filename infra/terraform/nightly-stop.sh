#!/bin/bash
# Installs a systemd timer that makes this VM deallocate itself every night.
# Run by Terraform (nightly-stop.tf). Safe to run again.
set -euo pipefail

cat > /usr/local/sbin/self-deallocate <<'SCRIPT'
#!/bin/bash
# Asks Azure to deallocate this VM, using the VM's own managed identity.
# A normal Linux shutdown is not enough: Azure would keep charging.
set -euo pipefail
imds="http://169.254.169.254/metadata"

vm_id=$(curl -sf -H "Metadata: true" \
  "$imds/instance/compute/resourceId?api-version=2021-02-01&format=text")
token=$(curl -sf -H "Metadata: true" \
  "$imds/identity/oauth2/token?api-version=2018-02-01&resource=https://management.azure.com/" |
  python3 -c 'import sys, json; print(json.load(sys.stdin)["access_token"])')

# The header goes through stdin so the token never shows in the process list.
printf 'Authorization: Bearer %s\n' "$token" |
  curl -sS --fail-with-body --retry 3 -X POST -H @- -H "Content-Length: 0" \
    "https://management.azure.com${vm_id}/deallocate?api-version=2024-07-01"
SCRIPT
chmod 0755 /usr/local/sbin/self-deallocate

cat > /etc/systemd/system/self-deallocate.service <<'UNIT'
[Unit]
Description=Deallocate this Azure VM
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/self-deallocate
UNIT

# Persistent=false: a missed 23:00 must not stop the VM on the next morning's start.
cat > /etc/systemd/system/self-deallocate.timer <<'UNIT'
[Unit]
Description=Deallocate this Azure VM every night

[Timer]
OnCalendar=*-*-* 23:00:00 Europe/Istanbul
Persistent=false
AccuracySec=1min

[Install]
WantedBy=timers.target
UNIT

systemctl daemon-reload
systemctl enable --now self-deallocate.timer
systemctl list-timers self-deallocate.timer --no-pager
