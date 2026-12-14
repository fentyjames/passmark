"""Re-encrypt every secret saved from System configuration with the current
primary CONFIG_ENCRYPTION_KEY.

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
