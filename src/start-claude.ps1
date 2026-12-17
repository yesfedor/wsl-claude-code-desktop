#Requires -Version 5.1
<#
.SYNOPSIS
  Проверяет claude.ai/cdn-cgi/trace (EXPECTED_IP / EXPECTED_LOC / EXPECTED_COLO) внутри netns claude-vpn
  и запускает официальный Claude Desktop нативным окном в Windows 11 через WSLg.
#>

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$RootDir = Split-Path -Parent $PSScriptRoot
$EnvFile = Join-Path $RootDir ".env"
$Distro = "ubuntu-claude"
if (Test-Path $EnvFile) {
    foreach ($line in Get-Content $EnvFile -Encoding UTF8) {
        if ($line -match '^\s*WSL_DISTRO\s*=\s*(.+)$') {
            $Distro = $Matches[1].Trim().Trim('"').Trim("'")
        }
    }
}

Write-Host "==> Проверяю шлюз claude-vpn и запускаю Claude Desktop..." -ForegroundColor Cyan
wsl -d $Distro -u root -- /usr/local/bin/claude-gate.sh desktop
