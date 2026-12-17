<#
.SYNOPSIS
  Start the PassMark HTTPS server (with ClamAV) automatically when you sign in.

.DESCRIPTION
  Registers a Windows scheduled task, "PassMark HTTPS server", that runs
  deploy\serve-lan-https.ps1 hidden at sign-in of the current user. That script
  starts Docker Desktop + ClamAV (+ Jitsi, MediaMTX), waits for ClamAV to load
  its definitions, frees -Port (default 8447) from an old PassMark server of
  this folder, then serves the app over HTTPS with daphne. If daphne exits, the
  task restarts it (every minute, up to 999 times).

  Sharing the PC with another server (e.g. the old afrilumen one):
  - If a ClamAV already answers on 127.0.0.1:3310 when you install, the task
    runs with -NoServices and uses it, instead of starting a second set of
    Docker containers. Force either way with -NoServices / -WithServices.
  - If another program already holds ports 443 and 80, the network-name task
    is not installed: that server owns passmark.internal's ports and the DNS
    port (53), and a second name server would clash with it.

  It runs at sign-in, not at boot, because Docker Desktop runs per user.
  Output goes to logs\serve-lan-https.log (rotated at 10 MB).

  When the community network name is on (Admin > Network), a second task,
  "PassMark network name", runs deploy\serve-lan-network.ps1: the name server
  and address watcher on their own, so restarting the app never stops the
  Wi-Fi's name lookups (docs\lan_network.md). Run this again after switching
  the name on to add it.

.EXAMPLE
  .\deploy\install-autostart.ps1              # install (or update) and start now
  .\deploy\install-autostart.ps1 -Hardened    # same, with config.settings.lan_https (HTTPS-only, Secure cookies)
  .\deploy\install-autostart.ps1 -Hardened -DryRun   # show what would be installed, change nothing
  .\deploy\install-autostart.ps1 -Port 8450   # serve on another port
  .\deploy\install-autostart.ps1 -NoStart     # install only
  .\deploy\install-autostart.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [switch]$Hardened,
    # PassMark's own HTTPS port. 8447 sits beside the afrilumen server (80/443/8001).
    [int]$Port = 8447,
    # Also serve 443/80 + the passmark.internal network name (off: own port only).
    [switch]$StandardPorts,
    # Don't start Docker helpers (ClamAV, Jitsi, MediaMTX); use ones already running.
    [switch]$NoServices,
    # Start them even though a ClamAV is already running (overrides the auto-detect).
    [switch]$WithServices,
    [switch]$NoStart,
    [switch]$Uninstall,
    # Print the task(s) that would be installed and change nothing.
    [switch]$DryRun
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

if ($Port -lt 1 -or $Port -gt 65535) { throw "Port must be 1-65535 (got $Port)." }
# Other servers' ports on this PC (afrilumen: 80/443/8001, Jitsi: 8443), as in serve-lan-https.ps1.
if ($Port -in @(80, 443, 8001, 8443)) { throw "Port $Port belongs to another server on this PC. Use PassMark's own port, e.g. -Port 8447." }
if ($NoServices -and $WithServices) { throw 'Use either -NoServices or -WithServices, not both.' }

# A ClamAV already answering on 3310 (another project's container, or one you
# started) is used as-is rather than starting a second set of containers.
$skipServices = [bool]$NoServices
if (-not $NoServices -and -not $WithServices) {
    $clamd = Get-NetTCPConnection -LocalPort 3310 -State Listen -ErrorAction SilentlyContinue
    if ($clamd) {
        $skipServices = $true
        Write-Host 'A ClamAV is already running on port 3310: the task will use it (-NoServices).' -ForegroundColor Yellow
    }
}

# True when a process belongs to THIS checkout (its command line or its
# parent's names this folder), as in serve-lan-https.ps1.
function Test-OursProcess($procId) {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $procId" -ErrorAction SilentlyContinue
    if (-not $proc) { return $false }
    $rootPat = [regex]::Escape($Root)
    if ([string]$proc.CommandLine -match $rootPat) { return $true }
    $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($proc.ParentProcessId)" -ErrorAction SilentlyContinue
    return [bool]($parent -and [string]$parent.CommandLine -match $rootPat)
}
# Both standard web ports held by some other program: it owns the network name.
$foreignWebPorts = @(443, 80 | Where-Object {
    $owners = Get-NetTCPConnection -LocalPort $_ -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique
    $owners -and -not ($owners | Where-Object { Test-OursProcess $_ })
}).Count -eq 2

$taskArgs = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Script`" -Port $Port -LogFile `"$Log`""
if ($Hardened) { $taskArgs += ' -Hardened' }
if ($skipServices) { $taskArgs += ' -NoServices' }
if ($StandardPorts) { $taskArgs += ' -StandardPorts' }
# The network name needs 443/80: no name-server task unless PassMark may use them.
$skipNameTask = $foreignWebPorts -or -not $StandardPorts

if ($DryRun) {
    Write-Host "Dry run: nothing is installed or started." -ForegroundColor Cyan
    Write-Host "  Task      : $TaskName (at sign-in of $env:USERDOMAIN\$env:USERNAME)"
    Write-Host "  Runs      : powershell.exe $taskArgs"
    Write-Host "  Serves    : https://<this-pc>:$Port/$(if ($Hardened) { '  (http:// redirects to https://)' })"
    Write-Host "  Ports     : $(if ($StandardPorts) { "$Port + 443/80" } else { "$Port only (443/80 left to other servers)" })"
    Write-Host "  Network name task: $(if (-not $StandardPorts) { 'skipped (own port only)' } elseif ($foreignWebPorts) { 'skipped (another server holds ports 443 and 80)' } else { 'installed if the network name is on' })"
    return
}

$user     = "$env:USERDOMAIN\$env:USERNAME"
$action   = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $taskArgs -WorkingDirectory $Root
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "PassMark Online over HTTPS (daphne :$Port) with ClamAV upload scanning. See deploy\install-autostart.ps1." `
    -Force | Out-Null
Write-Host "Scheduled task '$TaskName' installed: starts at sign-in of $user." -ForegroundColor Green
Write-Host "  Log: $Log"

# The network name's own task (deploy\serve-lan-network.ps1), only while the name
# is on and no other server already owns the web ports (and with them the name).
if ($skipNameTask) {
    $why = if ($foreignWebPorts) { "ports 443 and 80 belong to another server" } else { "PassMark keeps to its own port (-StandardPorts to change)" }
    Write-Host "No '$NetTask' task: $why." -ForegroundColor Yellow
} else {
    & $Python (Join-Path $Root 'manage.py') lan_address show *> $null
}
if (-not $skipNameTask -and $LASTEXITCODE -eq 0) {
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
} elseif (-not $skipNameTask) {
    Write-Host "Network name is off: no '$NetTask' task. Run this again after switching it on." -ForegroundColor Yellow
}

if (-not $NoStart) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Started: https://<this-pc>:$Port/  (ClamAV can take a few minutes to load before the app comes up; watch the log)" -ForegroundColor Cyan
}
