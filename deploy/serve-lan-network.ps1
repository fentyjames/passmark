<#
.SYNOPSIS
  Run the community network's name server and address watcher on their own.

.DESCRIPTION
  Starts `manage.py lan_dns serve` (the DNS responder for passmark.internal,
  which forwards every other name to the internet) and `manage.py lan_address
  watch` (keeps Jitsi and the LAN certificate on this PC's current address), and
  starts either one again if it stops. See docs\lan_network.md.

  It runs apart from the website server (serve-lan-https.ps1) on purpose: once
  the router sends the Wi-Fi's name lookups to this PC, stopping the name server
  stops the internet for everyone. Restarting the app after a change must not do
  that. When the scheduled task "PassMark network name" exists, serve-lan-https.ps1
  leaves both helpers to this script.

  With the network name switched off, the name server forwards every lookup and
  the watcher does nothing, so this is safe to leave running.

  Install it with deploy\install-autostart.ps1 (task "PassMark network name",
  started at sign-in, restarted if it ends).

.EXAMPLE
  .\deploy\serve-lan-network.ps1
  .\deploy\serve-lan-network.ps1 -LogFile logs\serve-lan-network.log
#>
param(
    # Append this script's own messages to a file instead of the console.
    [string]$LogFile = '',
    # Seconds between checks that both helpers are still running.
    [int]$CheckSeconds = 5
)

$ErrorActionPreference = 'Stop'
$Root   = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root 'venv\Scripts\python.exe'
$LogDir = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force $LogDir | Out-Null

if ($LogFile) {
    $LogFile = [IO.Path]::GetFullPath($LogFile)
    if ((Test-Path $LogFile) -and (Get-Item $LogFile).Length -gt 10MB) {
        Move-Item $LogFile "$LogFile.1" -Force
    }
}
function Say([string]$Text, [string]$Color = 'Gray') {
    if ($LogFile) {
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

if (-not (Test-Path $Python)) { throw "Missing: $Python" }

# A copy left over from an earlier run, or one the website server started
# before this task existed, would hold port 53: stop it first.
Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { [string]$_.CommandLine -match 'manage\.py"?\s+(lan_dns|lan_address)' } |
    ForEach-Object {
        Say "Stopping an old network helper (PID $($_.ProcessId))" 'Yellow'
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }

$specs = @(@('lan_dns', 'serve'), @('lan_address', 'watch'))
$running = @{}

function Start-Helper($spec) {
    $name = $spec[0]
    $p = Start-Process -FilePath $Python -ArgumentList (@('manage.py') + $spec) -WorkingDirectory $Root `
        -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $LogDir "$name.log") -RedirectStandardError (Join-Path $LogDir "$name.err.log")
    Say "Started $name (PID $($p.Id))" 'Green'
    return $p
}

Push-Location $Root
try {
    foreach ($s in $specs) { $running[$s[0]] = Start-Helper $s }
    while ($true) {
        Start-Sleep -Seconds $CheckSeconds
        foreach ($s in $specs) {
            $p = $running[$s[0]]
            if ($p.HasExited) {
                Say "$($s[0]) stopped (exit code $($p.ExitCode)); starting it again" 'Yellow'
                Start-Sleep -Seconds 2
                $running[$s[0]] = Start-Helper $s
            }
        }
    }
} finally {
    foreach ($p in $running.Values) {
        # venv\Scripts\python.exe is a launcher; the real interpreter is its child
        if ($p -and -not $p.HasExited) { & taskkill.exe /T /F /PID $p.Id 2>&1 | Out-Null }
    }
    Pop-Location
}
