<#
.SYNOPSIS
  Check Windows OpenSSH Server readiness for pull sync, and optionally register
  a scheduled task to host Agent Spending on Windows.
.NOTES
  Remote Windows machines do NOT need -InstallTask — only OpenSSH Server enabled.
#>
param(
  [switch]$InstallTask,
  [int]$Port = 8791
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $Root 'config.json'))) {
  Copy-Item (Join-Path $Root 'config.example.json') (Join-Path $Root 'config.json')
  Write-Output "==> Created config.json (add your SSH host aliases under machines.remotes)"
}

Write-Output "==> Checking OpenSSH Server (sshd)"
$sshd = Get-Service -Name sshd -ErrorAction SilentlyContinue
if (-not $sshd) {
  Write-Warning "OpenSSH Server is not installed. Run in elevated PowerShell:"
  Write-Warning "  Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0"
  Write-Warning "  Start-Service sshd; Set-Service sshd -StartupType Automatic"
} elseif ($sshd.Status -ne 'Running') {
  Write-Warning "sshd is installed but status is $($sshd.Status). Start it with: Start-Service sshd"
} else {
  Write-Output "    sshd is Running"
}

Write-Output "==> Checking tar (used to pull agent logs from this machine)"
if (Get-Command tar.exe -ErrorAction SilentlyContinue) {
  Write-Output "    tar.exe found"
} else {
  Write-Warning "tar.exe not found. It ships with Windows 10 version 1803 and later; update Windows or install bsdtar."
}

Write-Output "==> Checking detected agent directories under $env:USERPROFILE"
$agentPaths = @(
  '.claude\projects',
  '.gemini\antigravity-cli\brain',
  '.codex\sessions',
  '.codex\archived_sessions',
  '.gemini\tmp',
  '.local\share\opencode',
  '.local\share\amp\threads',
  '.factory\sessions',
  '.config\manicode\projects',
  '.config\manicode-dev\projects',
  '.config\manicode-staging\projects',
  '.hermes\state.db',
  '.pi\agent\sessions',
  '.local\share\goose\sessions',
  '.local\share\Block\goose\sessions',
  '.local\share\kilo\kilo.db',
  '.copilot\session-state',
  '.kimi\sessions',
  '.kimi-code\sessions',
  '.qwen\projects',
  '.qwen\tmp',
  '.openclaw\agents',
  '.clawdbot\agents',
  '.moltbot\agents',
  '.moldbot\agents',
  '.grok\sessions',
  '.zcode\cli\db\db.sqlite',
  '.cline\data\tasks',
  'AppData\Roaming\Code\User\globalStorage\saoudrizwan.claude-dev\tasks',
  'AppData\Roaming\Code - Insiders\User\globalStorage\saoudrizwan.claude-dev\tasks',
  'AppData\Roaming\Cursor\User\globalStorage\saoudrizwan.claude-dev\tasks',
  '.dsh\sessions'
)
foreach ($rel in $agentPaths) {
  $full = Join-Path $env:USERPROFILE $rel
  if (Test-Path $full) { Write-Output "    FOUND: $rel" }
}

if ($InstallTask) {
  Write-Output "==> Registering scheduled task 'AgentSpendingDashboard' (logon + daily 06:00 refresh via server.py)"
  # Windows PowerShell 5.1 (the default on Windows) has no `?.` operator, so keep this 5.1-compatible.
  $cmd = Get-Command python3 -ErrorAction SilentlyContinue
  if (-not $cmd) { $cmd = Get-Command python -ErrorAction Stop }
  $py = $cmd.Source
  $envCmd = "set BIND_HOST=127.0.0.1&& set PORT=$Port&& set REFRESH_HOUR=6&& `"$py`" `"$Root\server.py`""
  $action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c $envCmd" -WorkingDirectory $Root
  $trigger = New-ScheduledTaskTrigger -AtLogOn
  Register-ScheduledTask -TaskName "AgentSpendingDashboard" -Action $action -Trigger $trigger -Force | Out-Null
  Write-Output "    Registered. Start now with: Start-ScheduledTask -TaskName AgentSpendingDashboard"
}
