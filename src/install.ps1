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

function Copy-FileToWsl {
    param(
        [string]$DistroName,
        [string]$LocalPath,
        [string]$RemotePath,
        [string]$Mode = "644",
        [switch]$Binary
    )
    if (-not (Test-Path $LocalPath)) { return }
    if ($Binary) {
        $bytes = [System.IO.File]::ReadAllBytes($LocalPath)
    } else {
        $text = [System.IO.File]::ReadAllText($LocalPath, [System.Text.Encoding]::UTF8)
        $text = $text.Replace("`r`n", "`n").Replace("`r", "`n")
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($text)
    }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "wsl.exe"
    $psi.Arguments = "-d $DistroName -u root -- bash -c `"mkdir -p `$(dirname '$RemotePath') && cat > '$RemotePath' && chmod $Mode '$RemotePath'`""
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
    $proc.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
    $proc.StandardInput.BaseStream.Flush()
    $proc.StandardInput.Close()
    $stdOut = $proc.StandardOutput.ReadToEnd()
    $errOut = $proc.StandardError.ReadToEnd()
    $proc.WaitForExit()
    if ($proc.ExitCode -ne 0) {
        throw "Не удалось скопировать $LocalPath в ${RemotePath}: $stdOut $errOut"
    }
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
Write-Host "==> Передаю .env, иконку и скрипты внутрь '$Distro' (через stdin, без /mnt/c)..." -ForegroundColor Cyan

# Кладём shortcut.ico прямо в папку WSL-дистрибутива
$LocalIco = Join-Path $SrcDir "assets\app.ico"
if ((Test-Path $LocalIco) -and $WslDir -and (Test-Path $WslDir)) {
    Copy-Item -Force $LocalIco (Join-Path $WslDir "shortcut.ico")
}

Copy-FileToWsl -DistroName $Distro -LocalPath $EnvFile                                      -RemotePath "/etc/claude-guard/config.env"   -Mode "600"
Copy-FileToWsl -DistroName $Distro -LocalPath (Join-Path $SrcDir "scripts\render-singbox.py") -RemotePath "/usr/local/bin/render-singbox.py" -Mode "755"
Copy-FileToWsl -DistroName $Distro -LocalPath (Join-Path $SrcDir "scripts\claude-gate.sh")    -RemotePath "/usr/local/bin/claude-gate.sh"    -Mode "755"
Copy-FileToWsl -DistroName $Distro -LocalPath (Join-Path $SrcDir "scripts\provision.sh")      -RemotePath "/tmp/provision.sh"                -Mode "755"
if (Test-Path $LocalIco) {
    Copy-FileToWsl -DistroName $Distro -LocalPath $LocalIco -RemotePath "/usr/lib/wsl/claude-guard.ico" -Mode "644" -Binary
}

wsl -d $Distro -u root -- bash -c "bash /tmp/provision.sh && rm -f /tmp/provision.sh"
if ($LASTEXITCODE -ne 0) { throw "Ошибка при выполнении provision.sh" }

Write-Host "[STEP 3.1]"
Write-Host "==> Перезапускаю '$Distro' для активации systemd и appendWindowsPath=false..." -ForegroundColor Cyan
wsl --terminate $Distro
Write-Host "[STEP 3.2]"
Start-Sleep -Seconds 2

Write-Host "[STEP 4.1]"
Write-Host "==> Запускаю xray-claude + sing-box-claude + portfwd (проверка claude.ai/cdn-cgi/trace + открытие tun0)..." -ForegroundColor Cyan
$startCmd = @'
systemctl start claude-mounts.service 2>/dev/null || /usr/local/bin/claude-gate.sh apply-mounts --boot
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
