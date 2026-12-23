"""/ca.crt: the public LAN root certificate phones install (linked from Admin > Security)."""
import pytest

pytestmark = pytest.mark.django_db


def test_downloads_only_the_public_certificate(client, settings, tmp_path):
    certs = tmp_path / 'deploy' / 'certs'
    certs.mkdir(parents=True)
    (certs / 'lan-root-ca.crt').write_bytes(b'PUBLIC CERT')
    (certs / 'lan-root-ca.key').write_bytes(b'PRIVATE KEY')
    settings.BASE_DIR = tmp_path
    res = client.get('/ca.crt')
    assert res.status_code == 200
    assert b''.join(res.streaming_content) == b'PUBLIC CERT'
    assert res['Content-Type'] == 'application/x-x509-ca-cert'
    assert 'passmark-lan-root-ca.crt' in res['Content-Disposition']


def test_404_without_a_certificate(client, settings, tmp_path):
    settings.BASE_DIR = tmp_path
    assert client.get('/ca.crt').status_code == 404
    assert client.get('/install-cert/').status_code == 404


def test_install_guide(client, settings, tmp_path):
    certs = tmp_path / 'deploy' / 'certs'
    certs.mkdir(parents=True)
    (certs / 'lan-root-ca.crt').write_bytes(b'PUBLIC CERT')
    settings.BASE_DIR = tmp_path
    res = client.get('/install-cert/')
    body = res.content.decode()
    assert res.status_code == 200 and 'href="/ca.crt"' in body
    for device in ('android', 'ios', 'desktop'):
        assert f'data-install-device="{device}"' in body
    assert 'afrilumen' not in body.lower() and 'Offline-First' not in body
