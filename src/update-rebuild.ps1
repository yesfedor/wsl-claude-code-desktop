#Requires -Version 5.1
<#
.SYNOPSIS
  Видимое окно прогресса обновления WSL Claude Guard (Win11 Dark):
  ждёт закрытия старого окна, пересобирает dist\wsl-claude-guard.exe и запускает новую версию.
  .env, дистрибутив WSL и ярлыки не затрагиваются.
#>
param(
    [int]$ParentPid = 0
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# Сбрасываем переменные и PATH-хвосты PyInstaller, унаследованные от старого --onefile .exe,
# иначе новый .exe попытается грузить python312.dll из уже удалённой папки Temp\_MEI...
foreach ($v in @("_MEIPASS2", "_PYI_ARCHIVE_FILE", "_PYI_APPLICATION_HOME_DIR", "_PYI_PARENT_PROCESS_LEVEL", "_PYI_SPLASH_IPC", "PYTHONHOME", "PYTHONPATH")) {
    Remove-Item "Env:$v" -ErrorAction SilentlyContinue
}
if ($env:PATH) {
    $env:PATH = (($env:PATH -split ";") | Where-Object { $_ -and ($_ -notmatch "\\_MEI[0-9A-Za-z]+") }) -join ";"
}

$SrcDir  = $PSScriptRoot
$RootDir = Split-Path -Parent $SrcDir
$Exe     = Join-Path $RootDir "dist\wsl-claude-guard.exe"
$IcoPath = Join-Path $SrcDir "assets\app.ico"
$BuildPs = Join-Path $SrcDir "build-exe.ps1"

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

# --- Нативное тёмное окно прогресса в стиле Win11 (#202020 + терракота #d97757) ---
$form = New-Object System.Windows.Forms.Form
$form.Text = "Обновление WSL Claude Guard"
$form.Size = New-Object System.Drawing.Size(440, 165)
$form.StartPosition = [System.Windows.Forms.FormStartPosition]::CenterScreen
$form.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::FixedDialog
$form.MaximizeBox = $false
$form.MinimizeBox = $false
$form.ControlBox = $false
$form.TopMost = $true
$form.BackColor = [System.Drawing.Color]::FromArgb(32, 32, 32)
$form.ForeColor = [System.Drawing.Color]::FromArgb(243, 243, 243)
if (Test-Path $IcoPath) {
    try { $form.Icon = New-Object System.Drawing.Icon($IcoPath) } catch { }
}

$lblTitle = New-Object System.Windows.Forms.Label
$lblTitle.Text = "Обновление WSL Claude Guard"
$lblTitle.Font = New-Object System.Drawing.Font("Segoe UI", 11.5, [System.Drawing.FontStyle]::Bold)
$lblTitle.ForeColor = [System.Drawing.Color]::FromArgb(243, 243, 243)
$lblTitle.Location = New-Object System.Drawing.Point(20, 18)
$lblTitle.Size = New-Object System.Drawing.Size(395, 24)
$form.Controls.Add($lblTitle)

$lblStatus = New-Object System.Windows.Forms.Label
$lblStatus.Text = "Шаг 1 из 3: закрытие старой версии..."
$lblStatus.Font = New-Object System.Drawing.Font("Segoe UI", 9.5)
$lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(180, 180, 180)
$lblStatus.Location = New-Object System.Drawing.Point(20, 48)
$lblStatus.Size = New-Object System.Drawing.Size(395, 22)
$form.Controls.Add($lblStatus)

# Кастомный плавный Win11-прогрессбар (терракотовая полоса на тёмном треке)
$pbTrack = New-Object System.Windows.Forms.Panel
$pbTrack.Location = New-Object System.Drawing.Point(20, 82)
$pbTrack.Size = New-Object System.Drawing.Size(395, 6)
$pbTrack.BackColor = [System.Drawing.Color]::FromArgb(56, 56, 56)
$form.Controls.Add($pbTrack)

$pbFill = New-Object System.Windows.Forms.Panel
$pbFill.Location = New-Object System.Drawing.Point(0, 0)
$pbFill.Size = New-Object System.Drawing.Size(110, 6)
$pbFill.BackColor = [System.Drawing.Color]::FromArgb(217, 119, 87)
$pbTrack.Controls.Add($pbFill)

$lblHint = New-Object System.Windows.Forms.Label
$lblHint.Text = "Ваши настройки (.env) и Ubuntu сохраняются. Не запускайте программу вручную — она откроется сама."
$lblHint.Font = New-Object System.Drawing.Font("Segoe UI", 8.5)
$lblHint.ForeColor = [System.Drawing.Color]::FromArgb(135, 135, 135)
$lblHint.Location = New-Object System.Drawing.Point(20, 100)
$lblHint.Size = New-Object System.Drawing.Size(395, 36)
$form.Controls.Add($lblHint)

$script:phase = "wait_parent"
$script:buildProc = $null
$script:startAt = Get-Date
$script:animX = -110
$script:buildErr = ""
$script:outLog = Join-Path $env:TEMP "wcg-update-build.out.log"
$script:errLog = Join-Path $env:TEMP "wcg-update-build.err.log"
Remove-Item -Force -ErrorAction SilentlyContinue $script:outLog, $script:errLog

$pwshCmd = Get-Command pwsh -ErrorAction SilentlyContinue
$pwshExe = if ($pwshCmd) { $pwshCmd.Source } else { "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" }

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 40
$timer.Add_Tick({
    # Плавная анимация полоски прогресса
    $script:animX += 11
    if ($script:animX -gt $pbTrack.Width) { $script:animX = -$pbFill.Width }
    $pbFill.Left = $script:animX

    $elapsed = [int]((Get-Date) - $script:startAt).TotalSeconds
    $mm = "{0:D2}" -f [math]::Floor($elapsed / 60)
    $ss = "{0:D2}" -f ($elapsed % 60)

    if ($script:phase -eq "wait_parent") {
        $alive = $false
        if ($ParentPid -gt 0) {
            $p = Get-Process -Id $ParentPid -ErrorAction SilentlyContinue
            if ($p) { $alive = $true }
        }
        if (-not $alive -or $elapsed -ge 8) {
            $script:phase = "building"
            $lblStatus.Text = "Шаг 2 из 3: сборка новой версии... ($mm`:$ss)"
            try {
                $script:buildProc = Start-Process -FilePath $pwshExe `
                    -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$BuildPs`" -NoPrompt" `
                    -WorkingDirectory $RootDir `
                    -WindowStyle Hidden `
                    -RedirectStandardOutput $script:outLog `
                    -RedirectStandardError $script:errLog `
                    -PassThru
            } catch {
                $script:buildErr = $_.Exception.Message
                $script:phase = "failed"
            }
        }
    }
    elseif ($script:phase -eq "building") {
        $lblStatus.Text = "Шаг 2 из 3: сборка новой версии (~20–30 сек)... ($mm`:$ss)"
        if ($script:buildProc -and $script:buildProc.HasExited) {
            $rc = $script:buildProc.ExitCode
            if ($rc -eq 0 -and (Test-Path $Exe)) {
                $script:phase = "launching"
                $lblStatus.Text = "Шаг 3 из 3: запуск обновлённой версии..."
                $pbFill.Left = 0
                $pbFill.Width = $pbTrack.Width
                $pbFill.BackColor = [System.Drawing.Color]::FromArgb(108, 203, 95)
                try {
                    Start-Process -FilePath $Exe -WorkingDirectory $RootDir
                } catch { }
                $script:launchAt = Get-Date
            } else {
                $parts = @()
                if (Test-Path $script:errLog) {
                    $eTxt = ((Get-Content $script:errLog -Tail 12 -ErrorAction SilentlyContinue) -join "`n").Trim()
                    if ($eTxt) { $parts += $eTxt }
                }
                if (Test-Path $script:outLog) {
                    $oTxt = ((Get-Content $script:outLog -Tail 12 -ErrorAction SilentlyContinue) -join "`n").Trim()
                    if ($oTxt) { $parts += $oTxt }
                }
                $script:buildErr = ($parts -join "`n---`n").Trim()
                if (-not $script:buildErr) { $script:buildErr = "Код завершения сборки: $rc" }
                $script:phase = "failed"
            }
        }
    }
    elseif ($script:phase -eq "launching") {
        # Держим зелёный статус 1.5 сек, пока новое окно появляется
        if (((Get-Date) - $script:launchAt).TotalSeconds -ge 1.5) {
            $timer.Stop()
            $form.Close()
        }
    }
    elseif ($script:phase -eq "failed") {
        $timer.Stop()
        $form.Hide()
        [System.Windows.Forms.MessageBox]::Show(
            "Файлы обновлены, но автоматическая сборка завершилась с ошибкой.`n`nЗапустите build.bat в папке программы вручную.`n`nПодробности:`n$($script:buildErr)",
            "WSL Claude Guard — ошибка обновления",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Warning
        ) | Out-Null
        $form.Close()
    }
})

$timer.Start()
[void]$form.ShowDialog()
