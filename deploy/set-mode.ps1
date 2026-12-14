<#
.SYNOPSIS
  Switch the PassMark Edge Node between its three network doorways.

.DESCRIPTION
  One node, three ways in. This rewrites BOTH env files to agree, swaps the
  Jitsi web TLS cert for the mode, and restarts the affected services so a
  single `set-mode <mode>` is all it takes to move between:

    lan         LAN Wi-Fi  (school) - offline, self-signed, trust-once
    tailscale   Tailscale  (dev)    - mesh VPN, real cert, reach from anywhere
    cloudflare  Cloudflare (demo)   - public tunnel, trusted cert, no installs

  Mode-specific knobs live in deploy/modes/<mode>.env. Constants that must NEVER
  change per mode (JWT secret/issuer/audience, and JITSI_JWT_SUB which is the
  XMPP domain meet.jitsi) are left untouched.

.EXAMPLE
  .\deploy\set-mode.ps1 lan
  .\deploy\set-mode.ps1 tailscale
  .\deploy\set-mode.ps1 cloudflare -RegenCert
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('lan', 'tailscale', 'cloudflare')]
    [string]$Mode,

    # Force-regenerate the self-signed cert even if the host looks unchanged.
    [switch]$RegenCert,

    # Apply env changes but skip docker restarts (useful for a dry inspection).
    [switch]$NoRestart
)

$ErrorActionPreference = 'Stop'

# --- Paths -------------------------------------------------------------------
$Root        = Split-Path -Parent $PSScriptRoot          # E:\passmark
$DjangoEnv   = Join-Path $Root '.env'
$JitsiDir    = Join-Path $Root 'docker-jitsi-meet'
$JitsiEnv    = Join-Path $JitsiDir '.env'
$ProfilePath = Join-Path $PSScriptRoot "modes\$Mode.env"
$StateFile   = Join-Path $PSScriptRoot 'modes\.current'
$CfgKeys     = 'C:\Users\fenty\.jitsi-meet-cfg\web\keys'
$TailscaleExe = 'C:\Program Files\Tailscale\tailscale.exe'

foreach ($p in @($DjangoEnv, $JitsiEnv, $ProfilePath)) {
    if (-not (Test-Path $p)) { throw "Missing required file: $p" }
}

# --- Helpers -----------------------------------------------------------------
function Read-Profile([string]$path) {
    $h = @{}
    foreach ($line in Get-Content $path) {
        if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
        $k, $v = $line -split '=', 2
        $h[$k.Trim()] = $v.Trim()
    }
    return $h
}

function Set-EnvKey([string]$file, [string]$key, [string]$value) {
    $lines = Get-Content $file
    $found = $false
    $out = foreach ($line in $lines) {
        if ($line -match "^\s*$([regex]::Escape($key))\s*=") {
            $found = $true
            "$key=$value"
        } else { $line }
    }
    if (-not $found) { $out = @($out) + "$key=$value" }
    # Write UTF-8 without BOM so python-dotenv / django-environ read it cleanly.
    [IO.File]::WriteAllLines($file, $out, (New-Object Text.UTF8Encoding($false)))
    Write-Host ("  {0,-22} {1}={2}" -f (Split-Path $file -Leaf), $key, $value)
}

function Get-LanIPv4 {
    $idx = (Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
            Sort-Object RouteMetric | Select-Object -First 1).InterfaceIndex
    if ($idx) {
        $ip = (Get-NetIPAddress -InterfaceIndex $idx -AddressFamily IPv4 `
               -ErrorAction SilentlyContinue | Select-Object -First 1).IPAddress
        if ($ip) { return $ip }
    }
    # Fallback: first private, non-virtual IPv4.
    (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object {
            $_.IPAddress -match '^(192\.168|10\.|172\.(1[6-9]|2[0-9]|3[01]))\.' -and
            $_.InterfaceAlias -notmatch 'Loopback|vEthernet|WSL|Docker|Tailscale'
        } | Select-Object -First 1).IPAddress
}

function Invoke-Compose([string[]]$ComposeArgs) {
    Push-Location $JitsiDir
    try { & docker compose @ComposeArgs } finally { Pop-Location }
}

# --- Resolve mode-specific values --------------------------------------------
$cfg = Read-Profile $ProfilePath
$httpsPort = $cfg['AF_HTTPS_PORT']

# jitsiHost = what the BROWSER uses to load Jitsi (JITSI_DOMAIN / PUBLIC_URL host)
# hostName  = same, minus the port (for ALLOWED_HOSTS / cert SAN)
# advertise = the media IP the JVB tells clients to send RTP to
# appHost   = the host the Django app is reached at (same name, port 8001)
$jitsiHost = $null; $advertise = $null; $appHost = $null; $hostName = $null

switch ($Mode) {
    'lan' {
        $ip = $cfg['AF_LAN_IP']
        if ($ip -eq 'auto') { $ip = Get-LanIPv4 }
        if (-not $ip) { throw "Could not detect a LAN IPv4. Pin AF_LAN_IP in deploy/modes/lan.env." }
        $hostName  = $ip
        $jitsiHost = if ($httpsPort -eq '443') { $ip } else { "${ip}:$httpsPort" }
        $advertise = $ip
        $appHost   = $ip
    }
    'tailscale' {
        if (-not (Test-Path $TailscaleExe)) { throw "Tailscale not found at $TailscaleExe" }
        $tsHost = $cfg['AF_TS_HOST']
        $tsIp   = $cfg['AF_TS_IP']
        if ($tsHost -eq 'auto') {
            $status = (& $TailscaleExe status --json | ConvertFrom-Json)
            $tsHost = $status.Self.DNSName.TrimEnd('.')
        }
        if ($tsIp -eq 'auto') { $tsIp = (& $TailscaleExe ip -4).Trim() }
        if (-not $tsHost -or -not $tsIp) { throw "Tailscale not logged in? Run: tailscale up" }
        $hostName  = $tsHost
        $jitsiHost = if ($httpsPort -eq '443') { $tsHost } else { "${tsHost}:$httpsPort" }
        $advertise = $tsIp
        $appHost   = $tsHost
    }
    'cloudflare' {
        $hostName  = $cfg['AF_CF_MEET_HOST']
        $jitsiHost = $hostName            # 443 via tunnel - no port in the URL
        $appHost   = $cfg['AF_CF_APP_HOST']
        $advertise = $cfg['AF_JVB_ADVERTISE']
        if ($advertise -eq 'auto') { $advertise = Get-LanIPv4 }
    }
}

Write-Host ""
Write-Host "=========================================================" -ForegroundColor Cyan
Write-Host " PassMark Edge Node  ->  $($Mode.ToUpper()) mode" -ForegroundColor Cyan
Write-Host "=========================================================" -ForegroundColor Cyan
Write-Host "  Jitsi host  : $jitsiHost"
Write-Host "  App host    : $appHost"
Write-Host "  JVB media   : $advertise"
Write-Host "  TLS         : $($cfg['AF_TLS'])"
Write-Host ""

# --- 1. Django .env ----------------------------------------------------------
Write-Host "-> Updating Django .env" -ForegroundColor Yellow
Set-EnvKey $DjangoEnv 'PASSMARK_MODE' $Mode
Set-EnvKey $DjangoEnv 'JITSI_DOMAIN'   $jitsiHost
# sub is the XMPP domain - constant across modes. Repaired here in case it drifted.
Set-EnvKey $DjangoEnv 'JITSI_JWT_SUB'  'meet.jitsi'

# ALLOWED_HOSTS: keep the loopback base + this mode's app host + docker host.
$baseHosts = @('localhost', '127.0.0.1', '0.0.0.0', 'passmark.internal', 'passmark.local', 'host.docker.internal')
$allowed = ($baseHosts + $appHost) | Select-Object -Unique
Set-EnvKey $DjangoEnv 'ALLOWED_HOSTS' ($allowed -join ',')

# --- 2. Jitsi .env -----------------------------------------------------------
Write-Host "-> Updating docker-jitsi-meet .env" -ForegroundColor Yellow
Set-EnvKey $JitsiEnv 'PUBLIC_URL'        "https://$jitsiHost"
Set-EnvKey $JitsiEnv 'JVB_ADVERTISE_IPS' $advertise
Set-EnvKey $JitsiEnv 'HTTPS_PORT'        $httpsPort

# --- 3. TLS cert for the mode ------------------------------------------------
$prev = if (Test-Path $StateFile) { (Get-Content $StateFile -Raw).Trim() } else { '' }
$hostChanged = ($prev -ne "$Mode|$jitsiHost")

Write-Host "-> TLS: $($cfg['AF_TLS'])" -ForegroundColor Yellow
switch ($cfg['AF_TLS']) {

    'selfsigned' {
        if ($RegenCert -or $hostChanged -or -not (Test-Path (Join-Path $CfgKeys 'cert.crt'))) {
            # Mint a device-trustable leaf (serverAuth EKU + SAN incl.
            # passmark.internal/.local, so phones/iOS accept it) signed by the existing
            # Root CA (minted only if absent). Both daphne and Jitsi present the
            # leaf; devices install the Root CA once. See deploy/make_lan_cert.py.
            $py = Join-Path $Root 'venv\Scripts\python.exe'
            Write-Host "  Issuing leaf for $hostName + passmark.internal/.local (make_lan_cert.py)"
            & $py (Join-Path $PSScriptRoot 'make_lan_cert.py') --ip $hostName
            Copy-Item (Join-Path $Root 'deploy\certs\lan.crt') (Join-Path $CfgKeys 'cert.crt') -Force
            Copy-Item (Join-Path $Root 'deploy\certs\lan.key') (Join-Path $CfgKeys 'cert.key') -Force
            Invoke-Compose @('exec','-T','--user','root','web','chmod','644','/config/keys/cert.key','/config/keys/cert.crt')
            $exp = Join-Path $JitsiDir 'passmark-jitsi-lan.crt'
            Copy-Item (Join-Path $Root 'deploy\certs\lan-root-ca.crt') $exp -Force
            Write-Host "  Root CA for devices -> deploy\certs\lan-root-ca.crt (== $exp)" -ForegroundColor Green
            Write-Host "  NOTE: Leaf re-issued (Root CA kept - devices need no action); restart the app (serve-lan-https.ps1)." -ForegroundColor Yellow
        } else {
            Write-Host "  Existing cert reused (host unchanged). Use -RegenCert to force."
        }
    }

    'tailscale' {
        if ($cfg['AF_TS_REAL_CERT'] -eq '1') {
            Write-Host "  Minting a real cert via tailscale cert $hostName"
            Push-Location $CfgKeys
            try {
                & $TailscaleExe cert --cert-file cert.crt --key-file cert.key $hostName
            } finally { Pop-Location }
            Invoke-Compose @('exec','-T','--user','root','web','chmod','644','/config/keys/cert.key','/config/keys/cert.crt')
            Write-Host "  Real trusted cert installed - no device trust needed." -ForegroundColor Green
        } else {
            Write-Host "  AF_TS_REAL_CERT=0 -> keeping self-signed cert (devices must trust it)."
        }
    }

    'cloudflare-origin' {
        Write-Host "  Origin keeps its existing cert; Cloudflare is the trusted edge."
        Write-Host "  Ensure the tunnel is running:" -ForegroundColor Yellow
        Write-Host "    cloudflared tunnel run $($cfg['AF_CF_TUNNEL'])"
        Write-Host "  (config template: deploy/cloudflared/config.example.yml)"
    }
}

# --- 4. Restart services -----------------------------------------------------
if (-not $NoRestart) {
    Write-Host "-> Restarting Jitsi web + jvb" -ForegroundColor Yellow
    Invoke-Compose @('restart','web','jvb')
} else {
    Write-Host "-> -NoRestart set; skipping docker restart." -ForegroundColor DarkYellow
}

# --- 5. Persist state + final instructions -----------------------------------
[IO.File]::WriteAllText($StateFile, "$Mode|$jitsiHost")

Write-Host ""
Write-Host "Switched to $($Mode.ToUpper()) mode." -ForegroundColor Green
Write-Host ""
Write-Host "NEXT - restart Django so it reads the new .env:" -ForegroundColor Cyan
Write-Host "    python manage.py runserver 0.0.0.0:8001"
Write-Host ""
switch ($Mode) {
    'lan' {
        Write-Host "Reach the node at:  http://${appHost}:8001"
        Write-Host "Devices: same Wi-Fi + trust  docker-jitsi-meet\passmark-jitsi-lan.crt  once."
    }
    'tailscale' {
        Write-Host "Reach the node at:  http://${appHost}:8001   (devices need Tailscale + tailnet)"
        if ($cfg['AF_TS_REAL_CERT'] -eq '1') { Write-Host "No cert trust needed - Jitsi cert is real." }
    }
    'cloudflare' {
        Write-Host "Public demo URL:    https://$appHost   (Jitsi at https://$hostName)"
        Write-Host "Make sure  cloudflared tunnel run $($cfg['AF_CF_TUNNEL'])  is up."
    }
}
Write-Host ""
