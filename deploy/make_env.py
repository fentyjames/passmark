"""Create deploy/.env.local for the LAN Docker stack, with random secrets.

    python3 deploy/make_env.py            # writes deploy/.env.local
    python3 deploy/make_env.py --force    # overwrite an existing one (new secrets!)

Every __NAME__ placeholder in deploy/.env.local.example becomes one random
value, reused everywhere that name appears (so DB_PASSWORD and the password
inside DATABASE_URL always match). The generated file is gitignored: it holds
this server's real credentials and must never be committed. Back it up with
the platform backups -- losing it means losing the database password.
"""
import argparse
import re
import secrets
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / '.env.local.example'
TARGET = HERE / '.env.local'

_PLACEHOLDER = re.compile(r'__([A-Z][A-Z0-9_]*)__')


def render(template_text, token=secrets.token_urlsafe):
    values = {}

    def sub(m):
        name = m.group(1)
        if name not in values:
            # SECRET_KEY signs JWTs, grading tokens and the audit chain: make it long.
            # URL-safe alphabet, so values are safe inside DATABASE_URL.
            values[name] = token(50 if name == 'SECRET_KEY' else 24)
        return values[name]

    return _PLACEHOLDER.sub(sub, template_text), values


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--force', action='store_true', help='overwrite an existing deploy/.env.local')
    args = ap.parse_args(argv)
    if TARGET.exists() and not args.force:
        print(f'{TARGET} already exists; leaving it alone (use --force to regenerate).')
        return 0
    text, values = render(TEMPLATE.read_text(encoding='utf-8'))
    TARGET.write_text(text, encoding='utf-8')
    try:
        TARGET.chmod(0o600)
    except OSError:
        pass
    print(f'Wrote {TARGET} with {len(values)} generated secrets.')
    if 'SUPERUSER_PASSWORD' in values:
        print('First super admin password (shown once, change it after first sign-in):')
        print('  ' + values['SUPERUSER_PASSWORD'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
