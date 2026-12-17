#Requires -Version 5.1
<#
.SYNOPSIS
  Собирает src\setup.py в автономный Windows 11 GUI .exe (dist\wsl-claude-guard.exe),
  создаёт ярлык «WSL Claude Guard.lnk» в корне проекта и предлагает добавить ярлык на Рабочий стол.
#>
param(
    [switch]$NoPrompt
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$SrcDir = $PSScriptRoot
$RootDir = Split-Path -Parent $PSScriptRoot
$DistDir = Join-Path $RootDir "dist"
$WorkDir = Join-Path $SrcDir "build"
$ExePath = Join-Path $DistDir "wsl-claude-guard.exe"
$IcoPath = Join-Path $SrcDir "assets\app.ico"

# Проверяем, не запущен ли уже старый exe (иначе Windows не даст перезаписать файл)
$running = Get-Process -Name "wsl-claude-guard" -ErrorAction SilentlyContinue
if ($running) {
    Write-Host "==> Закрываю запущенный wsl-claude-guard.exe перед пересборкой..." -ForegroundColor Yellow
    $running | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 700
}

$env:PATH = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:PATH"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "==> uv не найден — устанавливаю uv автоматически..." -ForegroundColor Yellow
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    $env:PATH = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:PATH"
}

$iconArgs = @()
if (Test-Path $IcoPath) {
    $iconArgs = @("--icon", $IcoPath)
}

Write-Host "==> Собираю dist\wsl-claude-guard.exe (--noconsole, Win11 Fluent GUI + трей)..." -ForegroundColor Cyan

Set-Location $SrcDir
uv run `
    --with pyinstaller `
    --with pywebview `
    --with pystray `
    --with pillow `
    pyinstaller `
    --onefile `
    --noconsole `
    --noconfirm `
    --clean `
    --name "wsl-claude-guard" `
    --distpath "$DistDir" `
    --workpath "$WorkDir" `
    --specpath "$WorkDir" `
    @iconArgs `
    --add-data "$SrcDir\ui.html;." `
    --add-data "$RootDir\readme.html;." `
    --add-data "$SrcDir\assets;assets" `
    --collect-all webview `
    --collect-all pystray `
    "$SrcDir\setup.py"

if ($LASTEXITCODE -ne 0) { throw "Ошибка сборки PyInstaller" }

# Удаляем временные файлы сборки, чтобы проект оставался чистым
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $WorkDir, (Join-Path $SrcDir "__pycache__")

# Создаём ярлык «WSL Claude Guard.lnk» прямо в корневой папке проекта
function New-AppLnk($DestFolder) {
    $wsh = New-Object -ComObject WScript.Shell
    $lnkPath = Join-Path $DestFolder "WSL Claude Guard.lnk"
    $sc = $wsh.CreateShortcut($lnkPath)
    $sc.TargetPath = $ExePath
    $sc.WorkingDirectory = $RootDir
    $sc.Description = "WSL Claude Guard (isolated Claude Desktop & Opera VPN)"
    if (Test-Path $IcoPath) {
        $sc.IconLocation = "$IcoPath,0"
    }
    $sc.Save()
    return $lnkPath
}

$rootLnk = New-AppLnk $RootDir
Write-Host ""
Write-Host "Готово!" -ForegroundColor Green
Write-Host "  EXE:    $ExePath" -ForegroundColor Cyan
Write-Host "  Ярлык:  $rootLnk" -ForegroundColor Cyan

if (-not $NoPrompt) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $ans = [System.Windows.Forms.MessageBox]::Show(
            "Сборка завершена!`n`nЯрлык «WSL Claude Guard» уже создан в папке проекта.`nДобавить ярлык также на Рабочий стол?",
            "WSL Claude Guard — сборка завершена",
            [System.Windows.Forms.MessageBoxButtons]::YesNo,
            [System.Windows.Forms.MessageBoxIcon]::Question
        )
        if ($ans -eq [System.Windows.Forms.DialogResult]::Yes) {
            $deskLnk = New-AppLnk ([Environment]::GetFolderPath("Desktop"))
            Write-Host "  Рабочий стол: $deskLnk" -ForegroundColor Green
        }
    } catch {
        # Если окружение без GUI — просто пропускаем диалог
    }
}
