"""Re-encrypt every secret saved from System configuration with the current
primary CONFIG_ENCRYPTION_KEY, together with the encrypted copies of stock voucher codes.

Rotation: put the new key first in CONFIG_ENCRYPTION_KEY and keep the old one
after it (comma-separated), restart, run this command, then drop the old key.

  python manage.py reencrypt_config_secrets
"""
from django.core.management.base import BaseCommand

from apps.core import secrets_store


class Command(BaseCommand):
    help = 'Re-encrypt saved System configuration secrets with the current primary key.'

    def handle(self, *args, **options):
        done, unreadable = secrets_store.reencrypt_all()
        self.stdout.write(f'Re-encrypted {done} secret(s).')
        if unreadable:
            self.stderr.write(f'{unreadable} secret(s) could not be decrypted with any configured key; '
                              'save them again from System configuration.')
        from apps.exambank.services import code_vault
        done, unreadable = code_vault.reencrypt_all()
        self.stdout.write(f'Re-encrypted {done} stock voucher code(s).')
        if unreadable:
            self.stderr.write(f'{unreadable} stock voucher code(s) could not be decrypted with any configured '
                              'key; they can no longer be reprinted (revoke them and generate new stock).')
