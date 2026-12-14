"""Static checks on the serve script and firewall rules for the community
network name (they run on the host, outside pytest's reach)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / 'deploy' / 'serve-lan-https.ps1').read_text(encoding='utf-8')
FW = (ROOT / 'deploy' / 'firewall-lan.ps1').read_text(encoding='utf-8')


def test_script_starts_dns_and_watcher():
    assert "@('lan_dns', 'serve')" in SRC and "@('lan_address', 'watch')" in SRC
    assert "'lan_address', 'show'" in SRC
    # venv's python.exe is a launcher with the real interpreter as a child:
    # stop the whole tree, or lan_dns keeps port 53 after daphne ends
    assert "taskkill.exe /T /F /PID $h.Id" in SRC


def test_script_stops_stale_helpers_at_start():
    assert r'manage\.py"?\s+(lan_dns|lan_address)' in SRC


def test_port_80_endpoint_never_redirects():
    # only port 443 inherits -Hardened's redirectHttp; port 80 serves /welcome/ over HTTP
    assert "$extra = if ($p -eq 443) { $redirect } else { '' }" in SRC
    assert re.search(r'dual:80:[^"\n]*redirectHttp', SRC) is None


def test_firewall_opens_53_80_443():
    for proto, port in (('UDP', 53), ('TCP', 53), ('TCP', 80), ('TCP', 443)):
        assert re.search(rf"Proto = '{proto}'; Port = {port}\s*\}}", FW), (proto, port)


# ── the name server in its own task (restarting the app must not cut the Wi-Fi's DNS)
NET_PATH = ROOT / 'deploy' / 'serve-lan-network.ps1'
AUTO = (ROOT / 'deploy' / 'install-autostart.ps1').read_text(encoding='utf-8')
NET_TASK = "'PassMark network name'"


def _net():
    return NET_PATH.read_text(encoding='utf-8')


def test_network_runner_runs_both_helpers_and_restarts_them():
    src = _net()
    assert "@('lan_dns', 'serve')" in src and "@('lan_address', 'watch')" in src
    assert '.HasExited' in src                       # a helper that exits is started again
    assert r'manage\.py"?\s+(lan_dns|lan_address)' in src   # old copies stopped first
    assert 'taskkill.exe /T /F /PID' in src          # whole tree stopped on exit


def test_https_script_leaves_helpers_to_the_network_task():
    assert f'Get-ScheduledTask -TaskName {NET_TASK}' in SRC
    assert 'if (-not $separateHelpers)' in SRC


def test_autostart_installs_and_removes_the_network_task():
    assert NET_TASK in AUTO and 'serve-lan-network.ps1' in AUTO
    assert AUTO.count('Unregister-ScheduledTask') >= 2


def test_autostart_sets_root_before_using_it():
    # $Root was used for the network task's paths before it was set: the
    # installer stopped with "Cannot bind argument to parameter 'Path'"
    first_set = AUTO.index('$Root     =')
    first_use = min(AUTO.index(x) for x in ('Join-Path $Root',) if x in AUTO)
    assert first_set < first_use
