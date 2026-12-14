"""Private filesystem storage for sensitive account identity documents (outside MEDIA_ROOT)."""
import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateAccountStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(base_url=None)

    @property
    def base_location(self):
        root = getattr(settings, 'REGISTRATION_PRIVATE_ROOT', None)
        if not root:
            root = settings.BASE_DIR / 'private_media' / 'accounts'
        return str(root)

    @property
    def location(self):
        return os.path.abspath(self.base_location)


private_account_storage = PrivateAccountStorage()

# Backward-compatible aliases
PrivateRegistrationStorage = PrivateAccountStorage
private_registration_storage = private_account_storage
