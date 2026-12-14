"""Uploaded HTML/JS/SVG under /media/ must never render on our origin.

Chat attachments allow .html and .js and /media/ needs no login, so an
uploaded page used to run script with access to the viewer's localStorage
tokens. The dev/LAN media server (and nginx, see nginx/local.conf) now force a
download with a sandbox CSP; every media response gets nosniff.
"""
import re
from pathlib import Path

import pytest
from django.test import RequestFactory

from config.ranged_media import ACTIVE_CONTENT_EXTENSIONS, serve_ranged

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def media(tmp_path):
    (tmp_path / 'chat').mkdir()
    (tmp_path / 'chat' / 'att.html').write_text('<script>alert(1)</script>')
    (tmp_path / 'chat' / 'att.svg').write_text('<svg onload="alert(1)"/>')
    (tmp_path / 'chat' / 'photo.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    return tmp_path


@pytest.mark.parametrize('name', ['att.html', 'att.svg'])
def test_active_content_is_forced_download_and_sandboxed(media, name):
    req = RequestFactory().get(f'/media/chat/{name}')
    r = serve_ranged(req, f'chat/{name}', document_root=str(media))
    assert r.status_code == 200
    assert r['Content-Disposition'] == 'attachment'
    assert r['Content-Security-Policy'].startswith('sandbox')
    assert r['X-Content-Type-Options'] == 'nosniff'


def test_range_request_on_active_content_is_hardened_too(media):
    req = RequestFactory().get('/media/chat/att.html', HTTP_RANGE='bytes=0-3')
    r = serve_ranged(req, 'chat/att.html', document_root=str(media))
    assert r.status_code == 206
    assert r['Content-Disposition'] == 'attachment'


def test_images_still_render_inline(media):
    r = serve_ranged(RequestFactory().get('/media/chat/photo.png'), 'chat/photo.png',
                     document_root=str(media))
    assert r.status_code == 200
    assert not r.get('Content-Disposition', '').startswith('attachment')
    assert 'Content-Security-Policy' not in r
    assert r['X-Content-Type-Options'] == 'nosniff'


@pytest.mark.parametrize('conf_name', ['local.conf', 'cloud.conf'])
def test_nginx_location_covers_the_same_extensions(conf_name):
    conf = (ROOT / 'nginx' / conf_name).read_text(encoding='utf-8')
    m = re.search(r'location ~\* \^/media/\.\+\\\.\(([^)]+)\)\$', conf)
    assert m, f'active-content media location missing from nginx/{conf_name}'
    pattern = re.compile(r'^(' + m.group(1) + r')$', re.I)
    for ext in ACTIVE_CONTENT_EXTENSIONS:
        assert pattern.match(ext[1:]), ext
    block = conf[m.end():conf.index('}', m.end())]
    assert 'Content-Disposition "attachment"' in block
    assert 'sandbox' in block
