"""The LAN stack's credentials file is generated, never committed.

deploy/.env.local used to be tracked with default passwords a school would
plausibly deploy unchanged. It is now gitignored and generated from
deploy/.env.local.example by deploy/make_env.py with random secrets.
"""
import importlib.util
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / 'deploy' / '.env.local.example'


def _make_env():
    spec = importlib.util.spec_from_file_location('make_env', ROOT / 'deploy' / 'make_env.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_env_local_is_not_tracked():
    out = subprocess.run(['git', 'ls-files', 'deploy/.env.local'], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    assert out.strip() == ''


def test_template_has_no_real_secrets():
    text = EXAMPLE.read_text(encoding='utf-8')
    for line in text.splitlines():
        if re.match(r'^[A-Z_]*(PASSWORD|SECRET_KEY|SECRET|TOKEN)=', line):
            value = line.split('=', 1)[1]
            assert value == '' or value.startswith('__'), line


def test_render_fills_every_placeholder_consistently():
    text, values = _make_env().render(EXAMPLE.read_text(encoding='utf-8'))
    # No unfilled __NAME__ placeholder. (A bare '__' check was flaky: random
    # token_urlsafe secrets can legitimately contain two underscores.)
    assert not re.search(r'__[A-Z][A-Z0-9_]*__', re.sub(r'#.*', '', text))
    env = dict(l.split('=', 1) for l in text.splitlines() if '=' in l and not l.startswith('#'))
    assert env['DB_PASSWORD'] == env['POSTGRES_PASSWORD']
    assert f":{env['DB_PASSWORD']}@" in env['DATABASE_URL']
    assert len(env['SECRET_KEY']) >= 50
    # two runs never share secrets
    _, again = _make_env().render(EXAMPLE.read_text(encoding='utf-8'))
    assert again['SECRET_KEY'] != values['SECRET_KEY']
