<#
.SYNOPSIS
  Start the PassMark HTTPS server (with ClamAV) automatically when you sign in.

.DESCRIPTION
  Registers a Windows scheduled task, "PassMark HTTPS server", that runs
  deploy\serve-lan-https.ps1 hidden at sign-in of the current user. That script
  starts Docker Desktop + ClamAV (+ Jitsi, MediaMTX), waits for ClamAV to load
  its definitions, frees port 8001 from any old plain-HTTP runserver, then
  serves the app over HTTPS with daphne. If daphne exits, the task restarts it
  (every minute, up to 999 times).

  It runs at sign-in, not at boot, because Docker Desktop runs per user.
  Output goes to logs\serve-lan-https.log (rotated at 10 MB).

  When the community network name is on (Admin > Network), a second task,
  "PassMark network name", runs deploy\serve-lan-network.ps1: the name server
  and address watcher on their own, so restarting the app never stops the
  Wi-Fi's name lookups (docs\lan_network.md). Run this again after switching
  the name on to add it.

.EXAMPLE
  .\deploy\install-autostart.ps1              # install (or update) and start now
  .\deploy\install-autostart.ps1 -Hardened    # same, with config.settings.lan_sqlite
  .\deploy\install-autostart.ps1 -NoStart     # install only
  .\deploy\install-autostart.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [switch]$Hardened,
    [switch]$NoStart,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$TaskName = 'PassMark HTTPS server'
$Root     = Split-Path -Parent $PSScriptRoot
$Script   = Join-Path $PSScriptRoot 'serve-lan-https.ps1'
$Log      = Join-Path $Root 'logs\serve-lan-https.log'
$NetTask  = 'PassMark network name'
$NetScript = Join-Path $PSScriptRoot 'serve-lan-network.ps1'
$NetLog   = Join-Path $Root 'logs\serve-lan-network.log'
$Python   = Join-Path $Root 'venv\Scripts\python.exe'

if ($Uninstall) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed scheduled task '$TaskName'." -ForegroundColor Green
    } else {
        Write-Host "No scheduled task '$TaskName'."
    }
    if (Get-ScheduledTask -TaskName $NetTask -ErrorAction SilentlyContinue) {
        # stopping it stops the Wi-Fi's name lookups if the router still points here
        Stop-ScheduledTask -TaskName $NetTask -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $NetTask -Confirm:$false
        Write-Host "Removed scheduled task '$NetTask'." -ForegroundColor Green
    }
    return
}

$taskArgs = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Script`" -LogFile `"$Log`""
if ($Hardened) { $taskArgs += ' -Hardened' }

$user     = "$env:USERDOMAIN\$env:USERNAME"
$action   = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $taskArgs -WorkingDirectory $Root
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'PassMark Online over HTTPS (daphne :8001) with ClamAV upload scanning. See deploy\install-autostart.ps1.' `
    -Force | Out-Null
Write-Host "Scheduled task '$TaskName' installed: starts at sign-in of $user." -ForegroundColor Green
Write-Host "  Log: $Log"

# The network name's own task (deploy\serve-lan-network.ps1), only while the name is on.
& $Python (Join-Path $Root 'manage.py') lan_address show *> $null
if ($LASTEXITCODE -eq 0) {
    $netArgs   = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$NetScript`" -LogFile `"$NetLog`""
    $netAction = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $netArgs -WorkingDirectory $Root
    Register-ScheduledTask -TaskName $NetTask -Action $netAction -Trigger $trigger -Settings $settings `
        -Principal $principal -Description 'PassMark name server (passmark.internal) and address watcher, apart from the app. See deploy\serve-lan-network.ps1.' `
        -Force | Out-Null
    Write-Host "Scheduled task '$NetTask' installed: the name server runs on its own." -ForegroundColor Green
    Write-Host "  Log: $NetLog"
    # Start it even with -NoStart: it takes the name server over from a running
    # app server in a second, and the app server is then free to restart.
    if ((Get-ScheduledTask -TaskName $NetTask).State -ne 'Running') { Start-ScheduledTask -TaskName $NetTask }
} else {
    Write-Host "Network name is off: no '$NetTask' task. Run this again after switching it on." -ForegroundColor Yellow
}

if (-not $NoStart) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Started. ClamAV can take a few minutes to load before the app comes up; watch the log." -ForegroundColor Cyan
}
