"""SECRET_KEY can be rotated without breaking data stored at rest.

Stored hashes and ciphertexts use DATA_SECRET_KEY (apps/core/keys.py); only
sign-in tokens, sessions and signed links follow SECRET_KEY.
"""
from django.core import signing
from django.test import override_settings

from apps.accounts import guardians, mfa, sessions
from apps.core import backup, secrets_store
from apps.exambank.services import access_codes, guest_quota, visitors

OLD = 'old-key-' + 'x' * 50
NEW = 'new-key-' + 'y' * 56


def _stored_values():
    return {
        'voucher': access_codes.code_hash('ABCD2345EF'),
        'visitor': visitors.contact_hash('email', 'kid@example.com'),
        'guardian': guardians.identifier_digest('parent@example.com'),
        'device': sessions.hash_device_token('device-token-1'),
        'email': sessions.hash_email('user@example.com'),
        'recovery': mfa._hash_code('abcde12345'),
        'quota': guest_quota._hmac('c', 'cookie'),
        'manifest': backup.sign_manifest({'manifest_version': 1, 'files': []}),
    }


def test_rotating_secret_key_keeps_stored_data_readable():
    with override_settings(SECRET_KEY=OLD, DATA_SECRET_KEY=OLD, CONFIG_ENCRYPTION_KEY=''):
        before = _stored_values()
        mfa_blob = mfa._encrypt_secret('JBSWY3DPEHPK3PXP')
        config_blob = secrets_store._fernet().encrypt(b'api-key')

    with override_settings(SECRET_KEY=NEW, SECRET_KEY_FALLBACKS=[OLD],
                           DATA_SECRET_KEY=OLD, CONFIG_ENCRYPTION_KEY=''):
        assert _stored_values() == before
        assert mfa._decrypt_secret(mfa_blob) == 'JBSWY3DPEHPK3PXP'
        assert secrets_store._fernet().decrypt(config_blob) == b'api-key'


def test_data_key_defaults_to_secret_key():
    with override_settings(SECRET_KEY=OLD, DATA_SECRET_KEY=''):
        a = access_codes.code_hash('ABCD2345EF')
    with override_settings(SECRET_KEY=OLD, DATA_SECRET_KEY=OLD):
        assert access_codes.code_hash('ABCD2345EF') == a


def test_signed_links_survive_rotation_via_fallbacks():
    with override_settings(SECRET_KEY=OLD):
        token = signing.dumps('ORDER-1', salt='billing.return')
    with override_settings(SECRET_KEY=NEW, SECRET_KEY_FALLBACKS=[OLD]):
        assert signing.loads(token, salt='billing.return') == 'ORDER-1'
    with override_settings(SECRET_KEY=NEW, SECRET_KEY_FALLBACKS=[]):
        try:
            signing.loads(token, salt='billing.return')
        except signing.BadSignature:
            pass
        else:
            raise AssertionError('a link signed with an unlisted old key must be refused')


def test_settings_read_the_new_variables():
    src = open('config/settings/base.py', encoding='utf-8').read()
    assert "env.list('SECRET_KEY_FALLBACKS'" in src
    assert "DATA_SECRET_KEY = env('DATA_SECRET_KEY', default='') or SECRET_KEY" in src
