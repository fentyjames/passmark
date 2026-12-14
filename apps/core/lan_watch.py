"""Address watcher (`manage.py lan_address watch`).

When the server's address changes, Jitsi and the LAN certificate follow it:

- Jitsi gets `deploy/state/jitsi-lan.env` (PUBLIC_URL on the fixed name,
  JVB_ADVERTISE_IPS on the new address), passed to compose as a second
  --env-file. `docker-jitsi-meet/.env` is never edited.
- A new address the certificate doesn't name gets a re-issued leaf from
  deploy/make_lan_cert.py, which reuses the root CA, so no device reinstalls.
  daphne picks the new leaf up at its next start; the name is always covered.
- The change is audited as LAN_ADDRESS_CHANGE.

The DNS responder and the app's host list re-read the address on their own.
"""
import ipaddress
import logging
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings

from . import lan_network, runtime_config

logger = logging.getLogger(__name__)

JITSI_ENV = 'jitsi-lan.env'
STATE = 'lan_address'
CERT_TIMEOUT = 120


def _certs_dir():
    return Path(settings.BASE_DIR) / 'deploy' / 'certs'


def jitsi_env_path():
    return lan_network.STATE_DIR / JITSI_ENV


def write_jitsi_env(address):
    lan_network.STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = jitsi_env_path()
    path.write_text(f'PUBLIC_URL=https://{lan_network.NAME}:8443\n'
                    f'JVB_ADVERTISE_IPS={address}\n', encoding='utf-8')
    return path


def _load_leaf():
    from cryptography import x509
    try:
        return x509.load_pem_x509_certificate((_certs_dir() / 'lan.crt').read_bytes())
    except (OSError, ValueError):
        return None


def cert_ips():
    """IP addresses named in deploy/certs/lan.crt (as strings)."""
    from cryptography import x509
    leaf = _load_leaf()
    if leaf is None:
        return []
    try:
        san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return []
    return [str(ip) for ip in san.get_values_for_type(x509.IPAddress)]


def cert_covers(address):
    try:
        wanted = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ipaddress.ip_address(ip) == wanted for ip in cert_ips())


def jitsi_cert_dir():
    """Where Jitsi's web container reads cert.crt/cert.key."""
    explicit = getattr(settings, 'LAN_JITSI_CERT_DIR', '')
    if explicit:
        return Path(explicit)
    env = Path(settings.SERVICE_CONTROL_JITSI_DIR) / '.env'
    try:
        for line in env.read_text(encoding='utf-8').splitlines():
            if line.startswith('CONFIG='):
                return Path(line.split('=', 1)[1].strip()) / 'web' / 'keys'
    except OSError:
        pass
    return None


def _copy_cert_to_jitsi():
    dest = jitsi_cert_dir()
    if dest is None or not dest.is_dir():
        logger.warning('lan_watch: Jitsi cert folder not found; copy deploy/certs/lan.* by hand')
        return False
    shutil.copyfile(_certs_dir() / 'lan.crt', dest / 'cert.crt')
    shutil.copyfile(_certs_dir() / 'lan.key', dest / 'cert.key')
    return True


def reissue_cert(addresses):
    """Re-issue the leaf for these addresses, keeping the root CA."""
    argv = [sys.executable, str(Path(settings.BASE_DIR) / 'deploy' / 'make_lan_cert.py'),
            '--ip', *addresses]
    try:
        done = subprocess.run(argv, cwd=str(settings.BASE_DIR), capture_output=True,
                              text=True, timeout=CERT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning('lan_watch: certificate re-issue failed to run: %s', e)
        return False
    if done.returncode != 0:
        logger.warning('lan_watch: certificate re-issue failed: %s', (done.stderr or '')[-500:])
        return False
    return _copy_cert_to_jitsi()


def check_once():
    """Act on an address change. Returns {'old', 'new'} when it acted, else None."""
    if not runtime_config.network()['enabled']:
        return None
    new = lan_network.current_address()
    if not new:
        return None   # no private address right now: keep the last good config
    old = lan_network.read_state(STATE).get('address')
    if new == old and jitsi_env_path().exists():
        return None

    write_jitsi_env(new)
    if not cert_covers(new):
        keep = [ip for ip in cert_ips() if ip != new]
        reissue_cert([*keep, new])
    from . import service_control
    # Docker access only when the admin turned service control on (CLAUDE.md)
    if service_control.enabled():
        err = service_control.run_action('jitsi', 'start')
        if err:
            logger.warning('lan_watch: Jitsi restart returned %s', err)
    else:
        logger.warning('lan_watch: service control is off; restart Jitsi by hand to use %s', new)

    lan_network.write_state(STATE, {
        'address': new, 'previous': old,
        'changed_at': datetime.now(timezone.utc).isoformat(timespec='seconds')})
    from apps.accounts.audit_chain import record_admin_action
    record_admin_action(None, 'LAN_ADDRESS_CHANGE', 'network', 'lan_address',
                        before={'address': old}, after={'address': new})
    logger.info('lan_watch: server address %s -> %s', old, new)
    return {'old': old, 'new': new}
