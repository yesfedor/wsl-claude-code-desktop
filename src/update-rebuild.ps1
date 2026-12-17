#Requires -Version 5.1
<#
.SYNOPSIS
  Вызывается самим приложением после обновления файлов: ждёт закрытия старого окна,
  пересобирает dist\wsl-claude-guard.exe и запускает новую версию.
  .env, дистрибутив WSL и ярлыки не затрагиваются.
#>
param(
    [int]$ParentPid = 0
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$SrcDir = $PSScriptRoot
$RootDir = Split-Path -Parent $SrcDir
$Exe = Join-Path $RootDir "dist\wsl-claude-guard.exe"
Add-Type -AssemblyName System.Windows.Forms

if ($ParentPid -gt 0) {
    try { Wait-Process -Id $ParentPid -Timeout 15 -ErrorAction SilentlyContinue } catch { }
}
Start-Sleep -Milliseconds 800

try {
    & (Join-Path $SrcDir "build-exe.ps1") -NoPrompt
    if (-not (Test-Path $Exe)) { throw "dist\wsl-claude-guard.exe не появился после сборки" }
    Start-Process -FilePath $Exe -WorkingDirectory $RootDir
} catch {
    [System.Windows.Forms.MessageBox]::Show(
        "Файлы обновлены, но пересобрать программу автоматически не удалось.`n`nЗапустите build.bat в папке программы вручную.`n`nОшибка: $($_.Exception.Message)",
        "WSL Claude Guard — обновление",
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Warning
    ) | Out-Null
}
