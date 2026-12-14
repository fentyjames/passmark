"""Private storage for uploaded examination papers. Outside MEDIA_ROOT (which
is served without an auth check): an uploaded paper is source material for
reviewers, not something students download. The location is read from
settings on every use, never baked into a migration."""
import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateExamPaperStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(base_url=None)

    @property
    def base_location(self):
        return str(settings.EXAMBANK_PRIVATE_ROOT)

    @property
    def location(self):
        return os.path.abspath(self.base_location)


private_exam_storage = PrivateExamPaperStorage()
