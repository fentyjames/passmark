"""Files this feature touched keep the repo's LF endings (a CRLF rewrite turns a
150-line change into a 20k-line diff that conflicts with every other branch)."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LF_FILES = [
    'apps/core/lan_network.py', 'apps/core/lan_hosts.py', 'apps/core/lan_dns.py', 'apps/core/lan_watch.py',
    'apps/core/lan_diagnostics.py', 'apps/core/runtime_config.py',
    'apps/core/service_control.py', 'apps/core/views.py', 'config/settings/base.py',
    'config/settings/development.py', 'deploy/serve-lan-https.ps1',
    'deploy/firewall-lan.ps1', 'requirements.txt', 'templates/base.html',
    'templates/admin_tools/security.html',
]


@pytest.mark.parametrize('rel', LF_FILES)
def test_lf_line_endings(rel):
    assert b'\r\n' not in (ROOT / rel).read_bytes(), rel
