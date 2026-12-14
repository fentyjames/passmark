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


def test_base_refresh_stores_rotated_token():
    src = read('base.html')
    start = src.index("fetch('/api/v1/auth/refresh/'")
    block = src[start:start + 2000]
    assert "localStorage.setItem('refresh_token'" in block


def test_base_refresh_is_single_flight():
    src = read('base.html')
    start = src.index('_refreshing: null')
    block = src[start:start + 700]
    assert 'if (this._refreshing) return this._refreshing' in ' '.join(block.split())
    assert 'this._refreshing =' in block
    assert 'finally' in block


def test_base_refresh_tolerates_another_tab_rotating():
    src = read('base.html')
    start = src.index('async _doRefresh()')
    block = ' '.join(src[start:start + 1800].split())
    # a failed refresh whose token was already rotated by another tab is not a sign-out
    assert "const cur = localStorage.getItem('refresh_token')" in block
    assert "cur && cur !== r" in block
    assert 'return true' in block.split("cur && cur !== r")[1][:120]
