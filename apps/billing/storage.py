import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateBillingStorage(FileSystemStorage):
    """Stores manual payment receipts outside public MEDIA_ROOT."""

    def __init__(self):
        super().__init__(base_url=None)

    @property
    def base_location(self):
        return str(
            getattr(
                settings,
                'BILLING_PRIVATE_ROOT',
                os.path.join(settings.BASE_DIR, 'private_media', 'billing'),
            )
        )

    @property
    def location(self):
        return os.path.abspath(self.base_location)


private_billing_storage = PrivateBillingStorage()
