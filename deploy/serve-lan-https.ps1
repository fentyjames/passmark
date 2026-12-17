<#
.SYNOPSIS
  Serve the PassMark Django app over HTTPS on the LAN (offline-first school mode).

.DESCRIPTION
  WebRTC (camera/mic) only works in a "secure context": HTTPS, or localhost.
  When the app is served over plain HTTP at a LAN IP, the embedded Jitsi iframe
  inherits that INSECURE context and reports "WebRTC is not available" on every
  phone / other computer. This serves the app over HTTPS with daphne's TLS
  endpoint, reusing the SAME self-signed cert as Jitsi (SAN covers the LAN IP),
  so each device trusts ONE cert once and then has working video end-to-end.

  daphne (ASGI) is used instead of `runserver` so WebSockets (chat, AI tutor
  streaming, camera signalling) keep working over wss:// — runserver_plus is
  WSGI-only and would break them.

.EXAMPLE
  .\deploy\serve-lan-https.ps1
  .\deploy\serve-lan-https.ps1 -Port 8001 -SyncCert
  .\deploy\serve-lan-https.ps1 -Hardened
  .\deploy\serve-lan-https.ps1 -NoServices

  Before daphne starts, the helper services this machine runs in Docker are
  started (Docker Desktop first if it isn't running): ClamAV for upload
  scanning, Jitsi for meetings, MediaMTX for live streams. The script then
  waits (up to -ClamavWaitSeconds) for ClamAV to finish loading its virus
  definitions, so uploads are scanned from the first request. A service that
  can't start only prints a warning; the app still starts (uploads are then
  refused, not let through unscanned: scanning fails closed). Skip it with
  -NoServices. See docs\service_control.md.

  If the port is already held by another PassMark server (an old runserver or
  daphne from this folder), that process is stopped first. Anything else on the
  port is left alone and the script stops with an error.

  To start this automatically at sign-in (hidden, logged, restarted if it
  crashes), run deploy\install-autostart.ps1 once.
#>
[CmdletBinding()]
param(
    # PassMark's own HTTPS port. 8447 sits beside the afrilumen server, which
    # owns 80/443/8001 (and Jitsi 8443) on this PC.
    [int]$Port = 8447,
    # Ports that belong to other servers on this PC: never used by PassMark,
    # even when they happen to be free (e.g. afrilumen not started yet).
    [int[]]$ReservedPorts = @(80, 443, 8001, 8443),
    # Opt in to also serving the standard web ports 443/80 (and the
    # passmark.internal network name + DNS). Off by default, so PassMark keeps
    # to its own port and never takes 443/80 from another server, whichever
    # one starts first at sign-in.
    [switch]$StandardPorts,
    [string]$BindHost = '0.0.0.0',
    # Re-copy the live Jitsi cert/key into deploy/certs before starting (keeps
    # the "one trusted cert" guarantee if the Jitsi cert was regenerated).
    [switch]$SyncCert,
    # Opt-in hardened settings (config/settings/lan_https.py): DEBUG off, audit
    # log + rate limits + throttles on, Secure cookies, plain HTTP redirected to
    # https://. Needs a real SECRET_KEY.
    [switch]$Hardened,
    # Don't start ClamAV / Jitsi / MediaMTX (Docker) before the app.
    [switch]$NoServices,
    # How long to wait for ClamAV to answer after starting it (0 = don't wait).
    [int]$ClamavWaitSeconds = 600,
    # Append all output (services + daphne) to this file instead of the console.
    # Used by the sign-in task from deploy\install-autostart.ps1.
    [string]$LogFile = ''
)

$ErrorActionPreference = 'Stop'
if ($Port -in $ReservedPorts) {
    throw "Port $Port is reserved for another server on this PC ($($ReservedPorts -join ', ')). Pick PassMark's own port, e.g. -Port 8447."
}
$Root     = Split-Path -Parent $PSScriptRoot          # E:\passmark
$Python   = Join-Path $Root 'venv\Scripts\python.exe'
$CertDir  = Join-Path $PSScriptRoot 'certs'
$CrtRel   = 'deploy/certs/lan.crt'                     # relative: avoids Twisted
$KeyRel   = 'deploy/certs/lan.key'                     # endpoint Windows-colon issue
$JitsiKeys = 'C:\Users\fenty\.jitsi-meet-cfg\web\keys'

if ($SyncCert) {
    Copy-Item (Join-Path $JitsiKeys 'cert.crt') (Join-Path $CertDir 'lan.crt') -Force
    Copy-Item (Join-Path $JitsiKeys 'cert.key') (Join-Path $CertDir 'lan.key') -Force
    Write-Host "Synced cert from $JitsiKeys" -ForegroundColor Green
}

foreach ($f in @((Join-Path $CertDir 'lan.crt'), (Join-Path $CertDir 'lan.key'), $Python)) {
    if (-not (Test-Path $f)) { throw "Missing: $f" }
}

# Best-effort LAN IP for the printed URL (cert SAN must include it).
$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object {
        $_.IPAddress -match '^(192\.168|10\.|172\.(1[6-9]|2[0-9]|3[01]))\.' -and
        $_.InterfaceAlias -notmatch 'Loopback|vEthernet|WSL|Docker|Tailscale'
    } | Select-Object -First 1).IPAddress
if (-not $ip) { $ip = 'localhost' }

if ($LogFile) {
    $LogFile = [IO.Path]::GetFullPath($LogFile)
    New-Item -ItemType Directory -Force (Split-Path -Parent $LogFile) | Out-Null
    if ((Test-Path $LogFile) -and (Get-Item $LogFile).Length -gt 10MB) {
        Move-Item $LogFile "$LogFile.1" -Force
    }
}
function Say([string]$Text, [string]$Color = 'Gray') {
    if ($LogFile) {
        # shared write: programs started from the logged console (Docker
        # Desktop, daphne) keep the file open too
        # An older server started by this script may still hold the log open
        # (cmd's >> doesn't share write access) until it is stopped below: a
        # line that can't be written must not stop the restart.
        try {
            $fs = [IO.File]::Open($LogFile, 'Append', 'Write', 'ReadWrite')
            try {
                $b = [Text.Encoding]::UTF8.GetBytes(("[{0:yyyy-MM-dd HH:mm:ss}] {1}`r`n" -f (Get-Date), $Text))
                $fs.Write($b, 0, $b.Length)
            } finally { $fs.Dispose() }
        } catch { Write-Host $Text }
    }
    else { Write-Host $Text -ForegroundColor $Color }
}
# Run a native program; with -LogFile its stdout+stderr go to the log via cmd
# (PowerShell 5.1 turns redirected native stderr into errors).
function Run-Native([string[]]$Argv) {
    if ($LogFile) {
        $line = ($Argv | ForEach-Object { if ($_ -match '[\s"]') { '"' + $_ + '"' } else { $_ } }) -join ' '
        & cmd.exe /d /c "$line >> `"$LogFile`" 2>&1"
    } else {
        & $Argv[0] $Argv[1..($Argv.Length - 1)] | Out-Host
    }
    return $LASTEXITCODE
}

# True when a process belongs to THIS checkout: its command line, or its
# parent's (the venv launcher's child is a bare "python.exe manage.py ..."),
# names this folder. Other projects on the PC (e.g. E:\afrilumen, whose daphne
# and LAN helpers look just like ours) are never stopped.
function Test-OursProcess($proc) {
    if (-not $proc) { return $false }
    $rootPat = [regex]::Escape($Root)
    if ([string]$proc.CommandLine -match $rootPat) { return $true }
    $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($proc.ParentProcessId)" -ErrorAction SilentlyContinue
    return [bool]($parent -and [string]$parent.CommandLine -match $rootPat)
}

# Free the port if an older PassMark server (plain-HTTP runserver or daphne)
# from this folder holds it; refuse to touch anything else.
$holders = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique
foreach ($procId in $holders) {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $procId" -ErrorAction SilentlyContinue
    $cmd = if ($proc) { [string]$proc.CommandLine } else { '' }
    $ours = ($cmd -match 'manage\.py"?\s+runserver' -or $cmd -match 'daphne.*config\.asgi') -and (Test-OursProcess $proc)
    if (-not $ours) {
        throw "Port $Port is in use by another program (PID $procId): $cmd"
    }
    Say "Stopping the old PassMark server on port $Port (PID $procId)" 'Yellow'
    # runserver's autoreloader parent would start a new child: stop it too
    $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($proc.ParentProcessId)" -ErrorAction SilentlyContinue
    if ($parent -and [string]$parent.CommandLine -match 'manage\.py"?\s+runserver') {
        Stop-Process -Id $parent.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
}
if ($holders) { Start-Sleep -Seconds 2 }

# One port, both schemes: deploy\daphne_dual.py looks at each connection's
# first byte and hands TLS to the HTTPS layer, plain HTTP to the app (or, with
# -Hardened, whose cookies are Secure-only, a redirect to https://).
$redirect = if ($Hardened) { ':redirectHttp=1' } else { '' }
$endpoint = "dual:${Port}:privateKey=${KeyRel}:certKey=${CrtRel}:interface=${BindHost}${redirect}"

Write-Host ""
Write-Host "=========================================================" -ForegroundColor Cyan
Write-Host " PassMark app -> HTTPS + HTTP on one port (daphne)" -ForegroundColor Cyan
Write-Host "=========================================================" -ForegroundColor Cyan
Write-Host "  App URL   : https://${ip}:${Port}/"
Write-Host "  This PC   : https://127.0.0.1:${Port}/  or  http://localhost:${Port}/$(if ($Hardened) { '  (redirects to https)' })"
Write-Host "  Jitsi     : https://${ip}:8443   (same trusted cert)"
Write-Host "  Endpoint  : $endpoint"
Write-Host ""
Write-Host "ON EACH DEVICE (once): install/trust the ROOT CA, then open the App URL:" -ForegroundColor Yellow
Write-Host "    deploy\certs\lan-root-ca.crt   (== docker-jitsi-meet\passmark-jitsi-lan.crt)"
Write-Host "  NOTE: install the ROOT CA (lan-root-ca.crt), NOT the leaf lan.crt."
Write-Host "  Android: Settings > Security > Encryption & credentials > Install a certificate > CA"
Write-Host "  iOS:     AirDrop/email the .crt, Settings > Profile Downloaded > Install, then"
Write-Host "           General > About > Certificate Trust Settings > enable full trust"
Write-Host "  Windows: double-click .crt > Install > Local Machine > Trusted Root CAs"
Write-Host ""

if ($Hardened) {
    $env:DJANGO_SETTINGS_MODULE = 'config.settings.lan_https'
    $env:PASSMARK_HTTPS_PORT = "$Port"
    Write-Host "Settings  : config.settings.lan_https (hardened: DEBUG off, Secure cookies, http -> https)" -ForegroundColor Green
    & $Python (Join-Path $Root 'manage.py') check --deploy --fail-level ERROR
    if ($LASTEXITCODE -ne 0) { throw "Hardened settings failed 'manage.py check --deploy'." }
} else {
    $env:DJANGO_SETTINGS_MODULE = 'config.settings.development'
    Write-Host "Settings  : config.settings.development (DEBUG on). Use -Hardened for school use." -ForegroundColor Yellow
}
Push-Location $Root
try {
    if (-not $NoServices) {
        Say "Starting helper services (ClamAV, Jitsi, MediaMTX)..." 'Cyan'
        $code = Run-Native @($Python, 'manage.py', 'services', 'start', '--wait', "$ClamavWaitSeconds")
        if ($code -ne 0) {
            Say "Some services did not start; the app starts anyway (uploads are refused until ClamAV answers). Retry from Security settings or: manage.py services start" 'Yellow'
        }
    } else {
        # still say whether uploads are scanned (the Security-settings switch wins over env)
        Run-Native @($Python, 'manage.py', 'services', 'status', 'clamav') | Out-Null
    }
    # Community network name (docs/lan_network.md): only with -StandardPorts and
    # "Use passmark.internal" on in Admin > Network, also serve the standard web
    # ports, run the DNS responder and the address watcher. Port 80 never
    # redirects to https: the welcome pop-up and the phones' internet checks are
    # plain HTTP. Without -StandardPorts PassMark serves only its own port.
    $endpoints = @('-e', $endpoint)
    $helpers = @()
    $nameOn = $false
    if ($StandardPorts) {
        Run-Native @($Python, 'manage.py', 'lan_address', 'show') | Out-Null
        $nameOn = ($LASTEXITCODE -eq 0)
        # Another server on this PC already holds both web ports: it owns the
        # network name and its DNS, so leave that whole job to it.
        $webPortsTaken = @(443, 80 | Where-Object {
            Get-NetTCPConnection -LocalPort $_ -State Listen -ErrorAction SilentlyContinue }).Count -eq 2
        if ($webPortsTaken) {
            Say "Ports 443 and 80 belong to another server: skipping the network name (use https://<this-pc>:$Port/)" 'Yellow'
            $nameOn = $false
        }
    } else {
        Say "Own port only: https://<this-pc>:$Port/ (443/80 are left to other servers; -StandardPorts to serve them)" 'Cyan'
    }
    if ($nameOn) {
        foreach ($p in @(443, 80)) {
            if (Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue) {
                Say "Port $p is already in use: skipping it (passmark.internal then needs :$Port)" 'Yellow'
                continue
            }
            $extra = if ($p -eq 443) { $redirect } else { '' }
            $endpoints += @('-e', "dual:${p}:privateKey=${KeyRel}:certKey=${CrtRel}:interface=${BindHost}${extra}")
        }
        # With the "PassMark network name" task (deploy\serve-lan-network.ps1) the
        # name server runs on its own, so restarting the app never cuts the
        # Wi-Fi's DNS: leave the helpers to it.
        $separateHelpers = [bool](Get-ScheduledTask -TaskName 'PassMark network name' -ErrorAction SilentlyContinue)
        if (-not $separateHelpers) {
            # A helper left over from an earlier run (or one whose launcher was killed)
            # would hold port 53 and run a second watcher: stop it first.
            Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
                Where-Object { [string]$_.CommandLine -match 'manage\.py"?\s+(lan_dns|lan_address)' -and (Test-OursProcess $_) } |
                ForEach-Object {
                    Say "Stopping an old network helper (PID $($_.ProcessId))" 'Yellow'
                    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
                }
            $logDir = Join-Path $Root 'logs'
            New-Item -ItemType Directory -Force $logDir | Out-Null
            foreach ($h in @(@('lan_dns', 'serve'), @('lan_address', 'watch'))) {
                $name = $h[0]
                $helpers += Start-Process -FilePath $Python -ArgumentList (@('manage.py') + $h) -WorkingDirectory $Root `
                    -WindowStyle Hidden -PassThru `
                    -RedirectStandardOutput (Join-Path $logDir "$name.log") -RedirectStandardError (Join-Path $logDir "$name.err.log")
            }
            Say "Network name on: https://passmark.internal/ (DNS responder + address watcher started)" 'Green'
        } else {
            Say "Network name on: https://passmark.internal/ (name server runs in the 'PassMark network name' task)" 'Green'
        }
    }
    Say "Starting daphne: https://${ip}:${Port}/" 'Green'
    $code = Run-Native (@($Python, (Join-Path $PSScriptRoot 'daphne_dual.py')) + $endpoints + @('config.asgi:application'))
    Say "daphne exited with code $code" 'Yellow'
} finally {
    foreach ($h in $helpers) {
        # venv\Scripts\python.exe is a launcher; the real interpreter is its child
        if ($h -and -not $h.HasExited) { & taskkill.exe /T /F /PID $h.Id 2>&1 | Out-Null }
    }
    Pop-Location
}
exit $code
