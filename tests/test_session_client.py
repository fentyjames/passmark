"""Template contracts for session-aware sign-in (cheap static checks, like
tests/test_alpine_single_init.py)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / 'templates'


def read(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def test_both_bases_define_device_token_and_clear_keeps_it():
    for rel in ('base.html', 'accounts/auth_base.html'):
        src = read(rel)
        assert 'deviceToken()' in src and "'al-device-id'" in src, rel
        assert "removeItem('al-device-id')" not in src, rel
        assert 'removeItem("al-device-id")' not in src, rel
    base = read('base.html')
    # Auth.clear() body: from its definition to the method's closing '},'.
    start = base.index('clear()')
    clear_body = base[start:base.index('},', start)]
    assert 'removeItem' in clear_body
    assert 'al-device-id' not in clear_body


def test_login_and_register_send_device_token():
    assert 'device_token: Auth.deviceToken()' in read('accounts/login.html')
    assert 'device_token: Auth.deviceToken()' in read('accounts/register.html')


def test_base_refresh_uses_the_httponly_cookie_not_storage():
    """Rotated tokens arrive as HttpOnly cookies (apps/accounts/auth_cookies.py):
    the page must not store a JWT where a script could read it."""
    src = read('base.html')
    start = src.index("fetch('/api/v1/auth/refresh/'")
    block = src[start:start + 2000]
    assert "credentials:'same-origin'" in block
    assert "localStorage.setItem('refresh_token'" not in src
    assert "localStorage.setItem('access_token'" not in src


def test_base_refresh_is_single_flight():
    src = read('base.html')
    start = src.index('_refreshing: null')
    block = src[start:start + 700]
    assert 'if (this._refreshing) return this._refreshing' in ' '.join(block.split())
    assert 'this._refreshing =' in block
    assert 'finally' in block


def test_base_refresh_tolerates_another_tab_rotating():
    """A failed refresh is not a sign-out by itself: another tab may have rotated
    the shared cookie first. apiFetch retries the request once and signs out
    only if that retry is still 401."""
    src = read('base.html')
    start = src.index('async apiFetch(url, opts={}) {')
    block = ' '.join(src[start:src.index('async apiFetchQueued(')].split())
    assert 'await this.refresh(); const again = await send();' in block
    assert block.index('again.status === 401') < block.index('this.clear()')


def test_no_page_writes_the_access_cookie_or_stores_jwts():
    """The sign-in cookies are HttpOnly and only the server sets them."""
    for rel in ('base.html', 'accounts/auth_base.html', 'accounts/login.html',
                'accounts/register.html', 'accounts/join_waiting.html'):
        src = read(rel)
        assert "document.cookie = 'al_access=" not in src, rel
        assert "localStorage.setItem('access_token'" not in src, rel
        assert "localStorage.setItem('refresh_token'" not in src, rel
