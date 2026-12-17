#Requires -Version 5.1
<#
.SYNOPSIS
  Автоматически включает все системные компоненты Windows 11 для работы WSL 2/3 + WSLg:
  - Microsoft-Windows-Subsystem-Linux
  - VirtualMachinePlatform (низкоуровневая виртуализация, работает и на Windows 11 Home)
  - hypervisorlaunchtype = auto (bcdedit)
  - службы WSLService и vmcompute
  - обновление WSL (wsl --update) и версия по умолчанию 2
#>

$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

# Проверяем права администратора; если нет — перезапускаем с UAC
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $isAdmin) {
    Write-Host "==> Запрашиваю права Администратора (UAC)..." -ForegroundColor Yellow
    $pwsh = (Get-Command pwsh -ErrorAction SilentlyContinue)
    $exe = if ($pwsh) { $pwsh.Source } else { "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" }
    Start-Process -FilePath $exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit 0
}

Write-Host "==================================================================" -ForegroundColor Cyan
Write-Host "  WSL Claude Guard — автоматическая настройка WSL / виртуализации" -ForegroundColor Cyan
Write-Host "==================================================================" -ForegroundColor Cyan
Write-Host ""

$needReboot = $false

Write-Host "[1/5] Включаю компонент Microsoft-Windows-Subsystem-Linux..." -ForegroundColor Cyan
dism.exe /online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart
if ($LASTEXITCODE -eq 3010) { $needReboot = $true }

Write-Host ""
Write-Host "[2/5] Включаю Платформу виртуальной машины (VirtualMachinePlatform)..." -ForegroundColor Cyan
dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart
if ($LASTEXITCODE -eq 3010) { $needReboot = $true }

Write-Host ""
Write-Host "[3/5] Включаю запуск гипервизора Windows (bcdedit /set hypervisorlaunchtype auto)..." -ForegroundColor Cyan
bcdedit.exe /set hypervisorlaunchtype auto
if ($LASTEXITCODE -eq 0) { $needReboot = $true }

Write-Host ""
Write-Host "[4/5] Включаю службы WSLService и vmcompute (исправляет ошибку 0x80070422)..." -ForegroundColor Cyan
foreach ($svc in @("WSLService", "vmcompute", "HvHost")) {
    if (Get-Service -Name $svc -ErrorAction SilentlyContinue) {
        Set-Service -Name $svc -StartupType Manual -ErrorAction SilentlyContinue
        Write-Host "  + Служба $svc включена (Manual)" -ForegroundColor Green
    }
}

Write-Host ""
Write-Host "[5/5] Обновляю WSL и выставляю WSL 2 по умолчанию..." -ForegroundColor Cyan
if (Get-Command wsl -ErrorAction SilentlyContinue) {
    wsl --update
    wsl --set-default-version 2
} else {
    Write-Host "  Команда wsl появится сразу после перезагрузки Windows." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "==================================================================" -ForegroundColor Green
if ($needReboot) {
    Write-Host "  ГОТОВО! Теперь ОБЯЗАТЕЛЬНО перезагрузите компьютер один раз." -ForegroundColor Green
} else {
    Write-Host "  ГОТОВО! Компоненты Windows настроены." -ForegroundColor Green
}
Write-Host "  Важно: если ошибка виртуализации (0x80370102) останется после" -ForegroundColor Yellow
Write-Host "  перезагрузки — включите Intel VT-x или AMD SVM (SVM Mode) в BIOS." -ForegroundColor Yellow
Write-Host "==================================================================" -ForegroundColor Green
Write-Host ""
Read-Host "Нажмите Enter, чтобы закрыть это окно"
