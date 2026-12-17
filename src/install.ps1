#Requires -Version 5.1
<#
.SYNOPSIS
  Разворачивает изолированный WSL-дистрибутив ubuntu-claude с sing-box (netns killswitch),
  event-driven проверкой claude.ai/cdn-cgi/trace и официальным Claude Desktop через WSLg.
#>

$ErrorActionPreference = "Stop"
$env:WSL_UTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

function Read-DotEnv($Path) {
    if (-not (Test-Path $Path)) {
        throw "Файл $Path не найден! Скопируйте .env.example в .env и заполните VPN_URI и EXPECTED_IP."
    }
    $map = @{}
    foreach ($line in Get-Content $Path -Encoding UTF8) {
        $t = $line.Trim()
        if (-not $t -or $t.StartsWith("#") -or -not $t.Contains("=")) { continue }
        $idx = $t.IndexOf("=")
        $k = $t.Substring(0, $idx).Trim()
        $v = $t.Substring($idx + 1).Trim().Trim('"').Trim("'")
        $map[$k] = $v
    }
    return $map
}

function Convert-ToWslPath($WinPath) {
    $full = (Resolve-Path $WinPath).Path
    $drive = $full.Substring(0, 1).ToLower()
    $rest = $full.Substring(2).Replace("\", "/")
    return "/mnt/$drive$rest"
}

$SrcDir = $PSScriptRoot
$RootDir = Split-Path -Parent $PSScriptRoot
$EnvFile = Join-Path $RootDir ".env"
$cfg = Read-DotEnv $EnvFile

$Distro = if ($cfg["WSL_DISTRO"]) { $cfg["WSL_DISTRO"] } else { "ubuntu-claude" }
$WslDir = $cfg["WSL_DIR"]
$WslImage = $cfg["WSL_IMAGE"]

if (-not $cfg["VPN_URI"] -or $cfg["VPN_URI"] -like "*REPLACE_*") {
    throw "Заполните реальный VPN_URI в $EnvFile перед запуском!"
}

Write-Host "[STEP 1.1]"
Write-Host "==> Проверяю существующие WSL-дистрибутивы..." -ForegroundColor Cyan
$existing = (wsl -l -q) -replace "`0", "" | ForEach-Object { $_.Trim() } | Where-Object { $_ -ne "" }

if ($existing -contains $Distro) {
    Write-Host "==> Дистрибутив '$Distro' уже существует — обновляю конфиг и скрипты." -ForegroundColor Yellow
} else {
    if (-not (Test-Path $WslImage)) {
        throw "Образ WSL не найден: $WslImage"
    }
    New-Item -ItemType Directory -Force -Path $WslDir | Out-Null
    Write-Host "==> Импортирую '$Distro' в $WslDir из $WslImage..." -ForegroundColor Cyan
    wsl --import $Distro $WslDir $WslImage
    if ($LASTEXITCODE -ne 0) {
        Write-Host ""
        Write-Host "[ПОДСКАЗКА] Если ошибка 0x80370102 — включите VirtualMachinePlatform + Intel VT-x/AMD SVM в BIOS и перезагрузите ПК." -ForegroundColor Yellow
        Write-Host "[ПОДСКАЗКА] Если ошибка 0x80070422 — отключена служба WSLService. Нажмите «Проверка ПК -> Исправить автоматически»." -ForegroundColor Yellow
        throw "Ошибка wsl --import (код $LASTEXITCODE)"
    }
}

Write-Host "[STEP 1.2]"
$WslRoot = Convert-ToWslPath $RootDir
$WslSrc = Convert-ToWslPath $SrcDir
Write-Host "==> Копирую .env, иконку и скрипты внутрь '$Distro'..." -ForegroundColor Cyan

# Кладём shortcut.ico прямо в папку WSL-дистрибутива
$LocalIco = Join-Path $SrcDir "assets\app.ico"
if ((Test-Path $LocalIco) -and $WslDir -and (Test-Path $WslDir)) {
    Copy-Item -Force $LocalIco (Join-Path $WslDir "shortcut.ico")
}

$copyCmd = @"
mkdir -p /etc/claude-guard /usr/local/bin /usr/lib/wsl
cp '$WslRoot/.env' /etc/claude-guard/config.env
cp '$WslSrc/scripts/render-singbox.py' /usr/local/bin/render-singbox.py
cp '$WslSrc/scripts/claude-gate.sh' /usr/local/bin/claude-gate.sh
cp '$WslSrc/scripts/provision.sh' /tmp/provision.sh
[ -f '$WslSrc/assets/app.ico' ] && cp '$WslSrc/assets/app.ico' /usr/lib/wsl/claude-guard.ico || true
sed -i 's/\r$//' /etc/claude-guard/config.env /usr/local/bin/render-singbox.py /usr/local/bin/claude-gate.sh /tmp/provision.sh
chmod 600 /etc/claude-guard/config.env
chmod +x /usr/local/bin/render-singbox.py /usr/local/bin/claude-gate.sh /tmp/provision.sh
bash /tmp/provision.sh
rm -f /tmp/provision.sh
"@

$copyCmd = $copyCmd -replace "`r", ""
wsl -d $Distro -u root -- bash -c $copyCmd
if ($LASTEXITCODE -ne 0) { throw "Ошибка при выполнении provision.sh" }

Write-Host "[STEP 3.1]"
Write-Host "==> Перезапускаю '$Distro' для активации systemd и appendWindowsPath=false..." -ForegroundColor Cyan
wsl --terminate $Distro
Write-Host "[STEP 3.2]"
Start-Sleep -Seconds 2

Write-Host "[STEP 4.1]"
Write-Host "==> Запускаю xray-claude + sing-box-claude + portfwd (проверка claude.ai/cdn-cgi/trace + открытие tun0)..." -ForegroundColor Cyan
$startCmd = @'
systemctl start claude-netns.service
if [ "$(cat /etc/claude-guard/transport.mode 2>/dev/null)" = "xray" ]; then
  systemctl restart xray-claude.service
fi
systemctl restart sing-box-claude.service
systemctl restart claude-portfwd.service
echo "[STEP 4.2]"
/usr/local/bin/claude-gate.sh status
'@ -replace "`r", ""
wsl -d $Distro -u root -- bash -c $startCmd

Write-Host ""
Write-Host "Готово! Для запуска Claude Desktop используйте GUI или: .\src\start-claude.ps1" -ForegroundColor Green
Write-Host "Для проверки статуса и лога мини-ТСПУ:                  .\src\status.ps1" -ForegroundColor Green
