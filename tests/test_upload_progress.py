"""Every file upload shows progress (static/js/al-upload.js + al-upload.css).

Auth.apiFetch routes FormData bodies that carry a file through AlUpload (XHR
with upload progress, the upload tray, token refresh, Cancel). These checks
keep new code from slipping past it: no hand-rolled XMLHttpRequest uploaders,
no raw fetch() of a file body, and the shell wiring stays in place.
"""
import re
from pathlib import Path

from django.conf import settings

ROOT = Path(settings.BASE_DIR)
SOURCES = [p for p in list((ROOT / 'templates').rglob('*.html')) + list((ROOT / 'static' / 'js').rglob('*.js'))
           if 'vendor' not in p.parts and 'pyodide' not in p.parts]
ENGINE = ROOT / 'static' / 'js' / 'al-upload.js'


def _read(p):
    return p.read_text(encoding='utf-8')


def test_shell_loads_the_upload_engine_before_alpine():
    base = _read(ROOT / 'templates' / 'base.html')
    engine = base.index('<script defer src="/static/js/al-upload.js?v=')
    assert engine < base.index('/static/vendor/alpinejs-'), 'component JS must load before Alpine'
    assert '/static/css/al-upload.css?v=' in base


def test_api_fetch_routes_file_uploads_through_the_engine():
    base = _read(ROOT / 'templates' / 'base.html')
    body = base[base.index('async apiFetch(url, opts={}) {'):base.index('async apiFetchQueued(')]
    assert 'AlUpload.hasFile(opts.body)' in body and 'AlUpload.send(url, opts.body' in body
    assert body.index('AlUpload.send') < body.index('await fetch(url'), 'uploads must branch off before fetch()'


def test_no_hand_rolled_xhr_uploaders():
    offenders = [str(p.relative_to(ROOT)) for p in SOURCES
                 if p != ENGINE and 'new XMLHttpRequest' in _read(p)]
    assert offenders == [], f'use AlUpload.send / Auth.apiFetch instead: {offenders}'


def test_no_raw_fetch_of_a_form_body():
    """A FormData body must go through Auth.apiFetch / Fin.api / AlUpload, never fetch()."""
    pattern = re.compile(r'(?<![\w.])fetch\(\s*[^;]*?body:\s*(?:fd|form|formData|this\._body\(\)|new FormData)', re.S)
    offenders = []
    for p in SOURCES:
        for m in pattern.finditer(_read(p)):
            if len(m.group(0)) < 400:
                offenders.append(f'{p.relative_to(ROOT)}: {m.group(0)[:80]!r}')
    assert offenders == []


def test_engine_keeps_auth_and_fetch_semantics():
    js = _read(ENGINE)
    assert "typeof Auth !== 'undefined'" in js and 'window.Auth' not in js  # Auth is a const, not a window prop
    assert 'a.refresh()' in js, '401 must refresh the token once, like apiFetch'
    assert "new TypeError('Failed to fetch')" in js, 'network failure must reject like fetch() (offline queue relies on it)'
    assert "error_type: 'upload_cancelled'" in js and 'status: 499' in js
    assert "role\", \"progressbar\"" in js or 'role="progressbar"' in js
    assert "aria-live', 'polite'" in js


def test_cancelled_upload_is_not_reported_as_an_error():
    dlg = _read(ROOT / 'static' / 'js' / 'al-dialog.js')
    fn = dlg[dlg.index('function apiError(data, o) {'):]
    assert fn.index("'upload_cancelled'") < fn.index('fire(')


def test_tray_motion_respects_reduced_motion_and_theme_tokens():
    css = _read(ROOT / 'static' / 'css' / 'al-upload.css')
    assert '@media (prefers-reduced-motion: reduce)' in css
    assert 'html[data-motion="reduce"]' in css
    assert not re.search(r'#[0-9a-fA-F]{3,6}\b', css), 'use --t-* tokens, not raw hex'
    assert 'inset-inline-end' in css  # RTL-aware placement beside the FAB


def test_tray_strings_are_in_the_js_catalog_anchors():
    anchors = _read(ROOT / 'static' / 'js' / 'i18n.js')
    for s in ('Uploads', 'Cancel upload of %s', 'Uploaded. Processing on the server…', 'Upload cancelled.'):
        assert f"gettext('{s}')" in anchors, s
