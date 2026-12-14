"""List records whose uploaded file is missing from storage (audit F-16).

After media loss, rows still point at avatars, logos, watermarks or signatures
that no longer exist, and every page that shows them logs a 404. This reports
them; with --clear it empties those file fields (the files are already gone),
so pages fall back to initials, placeholders or "no logo".

    manage.py find_missing_media [--clear]
"""
from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import models


class Command(BaseCommand):
    help = 'Report (or --clear) file fields that point at files missing from storage.'

    def add_arguments(self, parser):
        parser.add_argument('--clear', action='store_true',
                            help='Empty the fields that point at missing files.')

    def handle(self, *args, clear=False, **options):
        missing = 0
        for model in apps.get_models():
            fields = [f for f in model._meta.concrete_fields if isinstance(f, models.FileField)]
            for field in fields:
                qs = (model._base_manager.exclude(**{field.name: ''})
                      .exclude(**{f'{field.name}__isnull': True}))
                gone = []
                for pk, name in qs.values_list('pk', field.name).iterator():
                    try:
                        exists = field.storage.exists(name)
                    except Exception:  # unreadable path / storage error: report it
                        exists = False
                    if not exists:
                        gone.append(pk)
                        self.stdout.write(f'{model._meta.label}.{field.name} pk={pk}: {name}')
                missing += len(gone)
                if clear and gone:
                    # update(), not save(): no thumbnails, signals or updated_at for a
                    # field whose file is already gone.
                    model._base_manager.filter(pk__in=gone).update(**{field.name: ''})
        verb = 'Cleared' if clear else 'Found'
        self.stdout.write(self.style.SUCCESS(f'{verb} {missing} missing file reference(s).'))
