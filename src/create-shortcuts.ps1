#Requires -Version 5.1
<#
.SYNOPSIS
  Создаёт готовые Windows-ярлыки (.lnk) в папке <проект>\lnk\ (и опционально на Рабочем столе).
#>
param(
    [switch]$AlsoDesktop
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$SrcDir = $PSScriptRoot
$RootDir = Split-Path -Parent $PSScriptRoot
$LnkDir = Join-Path $RootDir "lnk"
New-Item -ItemType Directory -Force -Path $LnkDir | Out-Null

# Читаем WSL_DISTRO из .env
$Distro = "ubuntu-claude"
$EnvFile = Join-Path $RootDir ".env"
if (Test-Path $EnvFile) {
    foreach ($line in Get-Content $EnvFile -Encoding UTF8) {
        if ($line -match '^\s*WSL_DISTRO\s*=\s*(.+)$') {
            $Distro = $Matches[1].Trim().Trim('"').Trim("'")
        }
    }
}

$pwshCmd = Get-Command pwsh -ErrorAction SilentlyContinue
$Pwsh = if ($pwshCmd) { $pwshCmd.Source } else { "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" }
$wtCmd = Get-Command wt -ErrorAction SilentlyContinue
$Wt = if ($wtCmd) { $wtCmd.Source } else { $null }
$WslExe = "$env:SystemRoot\System32\wsl.exe"
$CustomIco = Join-Path $SrcDir "assets\app.ico"
$DefaultIcon = if (Test-Path $CustomIco) { "$CustomIco,0" } else { "$WslExe,0" }

$wsh = New-Object -ComObject WScript.Shell

function New-Lnk($DestDir, $FileName, $TargetPath, $Arguments, $WorkingDir, $Description, $WindowStyle = 1, $IconLocation = "") {
    $full = Join-Path $DestDir $FileName
    $sc = $wsh.CreateShortcut($full)
    $sc.TargetPath = $TargetPath
    $sc.Arguments = $Arguments
    $sc.WorkingDirectory = $WorkingDir
    $sc.Description = $Description
    $sc.WindowStyle = $WindowStyle
    if ($IconLocation) { $sc.IconLocation = $IconLocation }
    $sc.Save()
    Write-Host "  + $full" -ForegroundColor Green
}

$targets = @($LnkDir)
if ($AlsoDesktop) {
    $targets += [Environment]::GetFolderPath("Desktop")
}

foreach ($dir in $targets) {
    Write-Host "==> Создаю ярлыки в: $dir" -ForegroundColor Cyan

    # 1. Claude Desktop (свёрнутое окно PowerShell -> сразу нативное окно Claude через WSLg)
    New-Lnk $dir "claude.lnk" $Pwsh `
        "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$SrcDir\start-claude.ps1`"" `
        $RootDir "Claude Desktop (isolated WSL $Distro)" 7 $DefaultIcon

    # 2. Brave EN-US внутри claude-vpn (с антифингерпринтингом Shields)
    New-Lnk $dir "brave.lnk" $WslExe `
        "-d $Distro -u root -- /usr/local/bin/claude-gate.sh brave" `
        $RootDir "Brave EN-US (isolated WSL $Distro)" 7 $DefaultIcon

    # 3. WSL Claude Guard GUI (собранный dist\wsl-claude-guard.exe или src\run-dev.bat)
    $BuiltExe = Join-Path $RootDir "dist\wsl-claude-guard.exe"
    if (Test-Path $BuiltExe) {
        $tuiTarget = $BuiltExe
        $tuiArgs = ""
        $tuiStyle = 1
    } else {
        $tuiTarget = "$env:SystemRoot\System32\cmd.exe"
        $tuiArgs = "/c `"$SrcDir\run-dev.bat`""
        $tuiStyle = 7
    }
    New-Lnk $dir "claude-guard.lnk" $tuiTarget $tuiArgs `
        $RootDir "WSL Claude Guard ($Distro)" $tuiStyle $DefaultIcon

    # 4. Изолированный терминал (Zsh / Bash / Claude Code CLI) внутри claude-vpn
    $bashTarget = if ($Wt) { $Wt } else { $WslExe }
    $bashArgs = if ($Wt) {
        "-d `"$RootDir`" wsl -d $Distro -u root -- /usr/local/bin/claude-gate.sh shell"
    } else {
        "-d $Distro -u root -- /usr/local/bin/claude-gate.sh shell"
    }
    New-Lnk $dir "claude-bash.lnk" $bashTarget $bashArgs `
        $RootDir "Isolated Bash / Claude CLI ($Distro)" 1 $DefaultIcon
}

Write-Host "Готово!" -ForegroundColor Green
