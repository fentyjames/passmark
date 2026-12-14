<#
.SYNOPSIS
  Open (or close) the Windows Firewall for the PassMark LAN edge node.

.DESCRIPTION
  Other devices on the same Wi-Fi need inbound access to these ports to join a
  video meeting hosted on this PC (and 443/80/53 for passmark.internal):
    TCP  8001   Django app over HTTPS (deploy/serve-lan-https.ps1)
    TCP  8443   Jitsi web (docker-jitsi-meet)
    UDP 10000   JVB media (the actual audio/video RTP)
  Same-host/localhost traffic bypasses the inbound firewall, which is why it
  worked on this PC but not on phones.

  Must run ELEVATED (Administrator). Idempotent: re-running replaces the rules.

.EXAMPLE
  # Add the rules (run as Administrator):
  .\deploy\firewall-lan.ps1
  # Remove them again:
  .\deploy\firewall-lan.ps1 -Remove
  # Restrict to the Private network profile only:
  .\deploy\firewall-lan.ps1 -Profile Private
#>
[CmdletBinding()]
param(
    [switch]$Remove,
    # Which network profiles the rules apply to. 'Any' is safest if Windows has
    # classified your Wi-Fi as Public; narrow to 'Private' for a trusted LAN.
    [ValidateSet('Any', 'Private', 'Domain', 'Public', 'Private,Domain')]
    [string]$Profile = 'Any'
)

$ErrorActionPreference = 'Stop'

# --- Require elevation -------------------------------------------------------
$admin = ([Security.Principal.WindowsPrincipal] `
    [Security.Principal.WindowsIdentity]::GetCurrent()
    ).IsInRole([Security.Principal.WindowsBuiltinRole]::Administrator)
if (-not $admin) {
    throw "Run this in an ELEVATED PowerShell (Administrator). See the comment header."
}

# Log everything so a self-elevated (auto-closing) window leaves evidence behind.
$LogPath = Join-Path $PSScriptRoot 'firewall-lan.log'
try { Start-Transcript -Path $LogPath -Force | Out-Null } catch {}

$rules = @(
    @{ Name = 'PassMark App HTTPS (8001/tcp)';  Proto = 'TCP'; Port = 8001  },
    @{ Name = 'PassMark Jitsi Web (8443/tcp)';  Proto = 'TCP'; Port = 8443  },
    @{ Name = 'PassMark Jitsi Media (10000/udp)'; Proto = 'UDP'; Port = 10000 },
    # community network name (docs/lan_network.md): https://passmark.internal,
    # the welcome pop-up over plain HTTP, and the local DNS responder
    @{ Name = 'PassMark Web HTTPS (443/tcp)';   Proto = 'TCP'; Port = 443   },
    @{ Name = 'PassMark Welcome HTTP (80/tcp)'; Proto = 'TCP'; Port = 80    },
    @{ Name = 'PassMark DNS (53/udp)';          Proto = 'UDP'; Port = 53    },
    @{ Name = 'PassMark DNS (53/tcp)';          Proto = 'TCP'; Port = 53    }
)

foreach ($r in $rules) {
    # Idempotent: drop any prior rule with this DisplayName first.
    Get-NetFirewallRule -DisplayName $r.Name -ErrorAction SilentlyContinue |
        Remove-NetFirewallRule -ErrorAction SilentlyContinue

    if ($Remove) {
        Write-Host ("Removed  {0}" -f $r.Name) -ForegroundColor DarkYellow
        continue
    }

    New-NetFirewallRule -DisplayName $r.Name -Direction Inbound -Action Allow `
        -Protocol $r.Proto -LocalPort $r.Port -Profile $Profile | Out-Null
    Write-Host ("Allowed  {0,-32} {1}/{2}  [{3}]" -f $r.Name, $r.Proto, $r.Port, $Profile) -ForegroundColor Green
}

Write-Host ""
Write-Host "Current PassMark firewall rules:" -ForegroundColor Cyan
Get-NetFirewallRule -DisplayName 'PassMark *' -ErrorAction SilentlyContinue |
    ForEach-Object {
        $pf = ($_ | Get-NetFirewallPortFilter)
        "{0,-34} {1,-7} {2}/{3}  enabled={4}" -f $_.DisplayName, $_.Direction, $pf.Protocol, $pf.LocalPort, $_.Enabled
    }

try { Stop-Transcript | Out-Null } catch {}
