"""Generate a device-trustable LAN cert chain for the PassMark edge node.

Phones (esp. iOS 13+) reject a self-signed TLS cert that lacks an
``extendedKeyUsage = serverAuth`` and/or uses a CA cert as the leaf. This mints
the mkcert-style structure that works on iOS, Android, Windows and macOS:

  * a Root CA   (CA:TRUE)  -> install/trust this ONCE on each device
  * a leaf cert (CA:FALSE, EKU serverAuth, SAN incl. passmark.internal,
    passmark.local + the LAN IP) -> what the app (daphne) and Jitsi both present, signed by the Root CA.

The Root CA is REUSED when deploy/certs/lan-root-ca.{crt,key} already exist, so
re-running this after the server's IP changes only re-issues the leaf and
devices that already trust the root keep working. Pass --new-ca to replace the
root (every device must then install it again).

Trust the root once and BOTH https://passmark.internal:8001 (app) and
https://passmark.internal:8443 (Jitsi) -- or the same URLs by IP or
passmark.local -- validate.

Why two names: phones (iOS/macOS, Android 12+) resolve *.local only via mDNS
and never ask the school's DNS server, so dnsmasq's passmark.local entry can
be ignored. .internal is ICANN-reserved for private networks (2024) and goes
through normal DNS, so dnsmasq answers it on every device.

Usage:
  venv/Scripts/python.exe deploy/make_lan_cert.py --ip 192.168.111.4
  venv/Scripts/python.exe deploy/make_lan_cert.py --ip 192.168.111.4 10.0.0.1 --names school.lan
"""
import argparse
import datetime as dt
import ipaddress
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

OUT = Path(__file__).resolve().parent / 'certs'
CA_CRT = OUT / 'lan-root-ca.crt'
CA_KEY = OUT / 'lan-root-ca.key'

# Always in the leaf SAN: the LAN names dnsmasq resolves (deploy/dnsmasq.conf)
# and that local_server's ALLOWED_HOSTS expects. The first is the leaf CN.
LAN_NAMES = ['passmark.internal', 'passmark.local', 'host.docker.internal']
LEAF_DAYS = 824   # iOS: <=825 days


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _write_key(path: Path, key):
    path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ))


def _write_cert(path: Path, cert):
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def _new_ca(now):
    ca_key = _key()
    ca_name = x509.Name([
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'PassMark'),
        x509.NameAttribute(NameOID.COMMON_NAME, 'PassMark LAN Root CA'),
    ])
    ca = (x509.CertificateBuilder()
          .subject_name(ca_name).issuer_name(ca_name)
          .public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number())
          .not_valid_before(now - dt.timedelta(days=1))
          .not_valid_after(now + dt.timedelta(days=3650))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .add_extension(x509.KeyUsage(
              digital_signature=False, content_commitment=False, key_encipherment=False,
              data_encipherment=False, key_agreement=False, key_cert_sign=True,
              crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),
                         critical=False)
          .sign(ca_key, hashes.SHA256()))
    return ca, ca_key


def _load_ca():
    ca = x509.load_pem_x509_certificate(CA_CRT.read_bytes())
    ca_key = serialization.load_pem_private_key(CA_KEY.read_bytes(), password=None)
    pub = serialization.PublicFormat.SubjectPublicKeyInfo
    if (ca.public_key().public_bytes(serialization.Encoding.DER, pub)
            != ca_key.public_key().public_bytes(serialization.Encoding.DER, pub)):
        raise SystemExit(f'{CA_KEY.name} does not match {CA_CRT.name}; '
                         'restore the matching key or re-run with --new-ca.')
    return ca, ca_key


def _parse_hosts(values):
    """Split --ip values into IP addresses and DNS names (set-mode.ps1 may pass either)."""
    ips, names = [], []
    for v in values:
        try:
            ips.append(ipaddress.ip_address(v))
        except ValueError:
            names.append(v)
    return ips, names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ip', nargs='+', default=['192.168.111.8'],
                    help='LAN IPv4 address(es) the node is reached at')
    ap.add_argument('--names', nargs='*', default=[],
                    help=f'extra DNS names for the SAN ({", ".join(LAN_NAMES)} always included)')
    ap.add_argument('--new-ca', action='store_true',
                    help='replace the Root CA (every device must re-install it)')
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    ips, ip_names = _parse_hosts(args.ip)

    # --- Root CA: reuse unless asked (or unable) -----------------------------
    reuse = CA_CRT.exists() and CA_KEY.exists() and not args.new_ca
    if reuse:
        ca, ca_key = _load_ca()
    else:
        ca, ca_key = _new_ca(now)
    leaf_end = now + dt.timedelta(days=LEAF_DAYS)
    if leaf_end > ca.not_valid_after_utc:
        leaf_end = ca.not_valid_after_utc
        print(f'WARNING: Root CA expires {ca.not_valid_after_utc:%Y-%m-%d}; leaf capped to it. '
              'Plan a --new-ca before then.')

    # --- Leaf (server) cert --------------------------------------------------
    dns = LAN_NAMES + ['localhost']
    for n in ip_names + args.names:
        if n not in dns:
            dns.append(n)
    all_ips = [ipaddress.ip_address('127.0.0.1')] + [i for i in ips if str(i) != '127.0.0.1']
    san = [x509.DNSName(n) for n in dns] + [x509.IPAddress(i) for i in all_ips]

    leaf_key = _key()
    ca_ski = ca.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    leaf = (x509.CertificateBuilder()
            .subject_name(x509.Name([
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'PassMark'),
                x509.NameAttribute(NameOID.COMMON_NAME, LAN_NAMES[0])]))
            .issuer_name(ca.subject)
            .public_key(leaf_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(leaf_end)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(
                digital_signature=True, content_commitment=False, key_encipherment=True,
                data_encipherment=False, key_agreement=False, key_cert_sign=False,
                crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ca_ski), critical=False)
            .sign(ca_key, hashes.SHA256()))

    written = []
    if not reuse:
        _write_key(CA_KEY, ca_key)
        _write_cert(CA_CRT, ca)
        written += [CA_CRT.name, CA_KEY.name]
    _write_key(OUT / 'lan.key', leaf_key)
    _write_cert(OUT / 'lan.crt', leaf)
    written += ['lan.crt', 'lan.key']

    print('Wrote:')
    for f in written:
        print('  deploy/certs/' + f)
    print('\nLeaf SAN: ' + ', '.join(dns + [str(i) for i in all_ips]))
    if reuse:
        print('Root CA REUSED -- devices that already trust it need no action.')
    else:
        print('NEW Root CA -- install/trust deploy/certs/lan-root-ca.crt on each DEVICE (once).')
    print('Servers present deploy/certs/lan.crt (app + Jitsi). Restart them to pick it up.')


if __name__ == '__main__':
    main()
