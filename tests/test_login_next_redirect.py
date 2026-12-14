"""The login page's ?next= target must stay on this site (audit F-01: open redirect).

`alSafeNext()` in templates/accounts/login.html decides where the browser goes after
a password or MFA sign-in. The behaviour test runs the real function from the template
in Node (same WHATWG URL parser as browsers); it is skipped where Node is missing.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

LOGIN = Path(__file__).resolve().parent.parent / 'templates' / 'accounts' / 'login.html'


def _source():
    return LOGIN.read_text(encoding='utf-8')


def _helper():
    m = re.search(r'  function alSafeNext\(raw\) \{.*?\n  \}\n', _source(), re.S)
    assert m, 'alSafeNext() not found in login.html'
    return m.group(0)


def test_every_post_login_redirect_goes_through_the_helper():
    src = _source()
    # Password sign-in and MFA verify both redirect after sign-in.
    assert src.count("alSafeNext(new URLSearchParams(window.location.search).get('next'))") == 2
    # The old prefix-only check let "//host" and "/\host" through.
    assert "targetUrl.startsWith('/')" not in src


REFUSED = [
    '//example.org/phish',
    '/\\example.org/phish',
    '/\\/example.org',
    '/\t/example.org',
    '/\n/example.org',
    '/.//example.org',
    '/./\\example.org',
    'https://example.org/',
    'javascript:alert(1)',
    'example.org',
    '',
    '/login/',
    '/login?next=/x',
]
ALLOWED = {
    '/': '/',
    '/exams/practice/': '/exams/practice/',
    '/courses/abc/?tab=2#notes': '/courses/abc/?tab=2#notes',
    '/%2F/example.org': '/%2F/example.org',  # stays a path on this site
}


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_helper_refuses_other_sites_and_keeps_local_paths():
    cases = REFUSED + list(ALLOWED)
    js = (
        "const window={location:{origin:'https://passmark.local:8001'}};\n"
        + _helper()
        + f"\nconsole.log(JSON.stringify({json.dumps(cases)}.map(alSafeNext)));"
    )
    out = subprocess.run(['node', '-e', js], capture_output=True, text=True, timeout=30, check=True)
    got = dict(zip(cases, json.loads(out.stdout)))
    for c in REFUSED:
        assert got[c] is None, f'{c!r} should be refused, got {got[c]!r}'
    for c, want in ALLOWED.items():
        assert got[c] == want, f'{c!r} -> {got[c]!r}, want {want!r}'
