"""Model signals of the exam bank."""
import logging

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import WrittenAnswer

logger = logging.getLogger(__name__)


@receiver(post_delete, sender=WrittenAnswer)
def drop_written_answer_photo(sender, instance, **kwargs):
    """A deleted written answer (directly or with its sitting) takes its photo
    with it, once the delete has committed."""
    if not instance.photo:
        return
    name, storage = instance.photo.name, instance.photo.storage

    def _delete():
        try:
            storage.delete(name)
        except Exception:   # a stray file must never fail the delete
            logger.exception('Could not delete written answer photo %s', name)

    transaction.on_commit(_delete)
