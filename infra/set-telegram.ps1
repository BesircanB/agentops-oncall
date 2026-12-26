# Connects your Telegram bot: stores its token and your chat id on the server
# as a Kubernetes Secret. Only this one chat can approve fixes.
# What you paste is not shown and not saved anywhere else.
#
#   .\infra\set-telegram.ps1

$ErrorActionPreference = "Stop"

$secure = Read-Host "Paste your Telegram bot token and press Enter (nothing will show)" -AsSecureString
$token = (New-Object System.Net.NetworkCredential("", $secure)).Password.Trim()
if ($token -notmatch '^\d{6,12}:[A-Za-z0-9_-]{30,}$') { throw "That does not look like a bot token. BotFather shows it as 123456789:ABC..." }

function Invoke-Telegram([string]$Method, [hashtable]$Body = @{}) {
    try {
        $json = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json))
        (Invoke-RestMethod -Method Post -TimeoutSec 40 -ContentType "application/json" -Body $json "https://api.telegram.org/bot$token/$Method").result
    } catch {
        # Not the original error, because it could show the token.
        throw "Telegram refused '$Method'. Is the token right? If the bot already runs on the server, stop it first: kubectl -n oncall scale deploy/bot --replicas=0"
    }
}

$bot = Invoke-Telegram "getMe"
$code = Get-Random -Minimum 1000 -Maximum 9999
Write-Host ""
Write-Host "Open https://t.me/$($bot.username) in Telegram, press Start, and send this number: $code"
Write-Host "Waiting for up to 3 minutes..."

# The number proves that the chat is yours and not a stranger's.
$chat = $null
$offset = 0
$end = (Get-Date).AddMinutes(3)
while (-not $chat -and (Get-Date) -lt $end) {
    foreach ($update in @(Invoke-Telegram "getUpdates" @{ offset = $offset; timeout = 20 })) {
        if (-not $update.update_id) { continue }
        $offset = $update.update_id + 1
        if ($update.message.chat.type -eq "private" -and "$($update.message.text)".Trim() -eq "$code") { $chat = $update.message.chat.id }
    }
}
if (-not $chat) { throw "The number did not arrive. Run this again." }

# Through stdin, so the token never appears in a command line.
@"
apiVersion: v1
kind: Secret
metadata: {name: telegram, namespace: oncall}
stringData: {TELEGRAM_BOT_TOKEN: "$token", TELEGRAM_CHAT_ID: "$chat"}
"@ | kubectl apply -f -
if ($LASTEXITCODE -ne 0) { throw "Could not save it. Is the server reachable? Try .\infra\start.ps1 first." }

Invoke-Telegram "sendMessage" @{ chat_id = $chat; text = "Connected. Incidents of your shop will arrive here." } | Out-Null
Write-Host "Saved. You should see a message from the bot."
