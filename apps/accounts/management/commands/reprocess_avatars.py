"""Re-encode existing user avatars to small JPEG thumbnails.

New uploads are downscaled automatically in ``User.save()`` (see
``apps.accounts.models.resize_avatar_file``). This command retro-fits avatars
that were uploaded before that logic existed.

    python manage.py reprocess_avatars            # process all, skip already-small
    python manage.py reprocess_avatars --force    # process even already-small files
    python manage.py reprocess_avatars --dry-run  # report only, change nothing
"""
from django.core.management.base import BaseCommand
from django.core.files.base import ContentFile

from apps.accounts.models import User, AVATAR_MAX_EDGE, AVATAR_JPEG_QUALITY


class Command(BaseCommand):
    help = "Downscale/re-encode existing user avatars to small JPEG thumbnails."

    def add_arguments(self, parser):
        parser.add_argument('--force', action='store_true',
                            help='Reprocess even avatars already within the size limit.')
        parser.add_argument('--dry-run', action='store_true',
                            help='Report what would change without writing anything.')

    def handle(self, *args, **opts):
        from io import BytesIO
        from PIL import Image, ImageOps

        force = opts['force']
        dry = opts['dry_run']
        qs = User.objects.exclude(avatar='').exclude(avatar__isnull=True)
        total = qs.count()
        self.stdout.write(f"Found {total} user(s) with an avatar.")

        changed = skipped = failed = 0
        for user in qs.iterator():
            field = user.avatar
            try:
                field.open()
                before = field.size
                img = ImageOps.exif_transpose(Image.open(field))
                w, h = img.size
            except Exception as exc:
                failed += 1
                self.stderr.write(self.style.WARNING(f"  ! {user.email}: cannot read ({exc})"))
                continue

            already_small = max(w, h) <= AVATAR_MAX_EDGE and field.name.lower().endswith('.jpg')
            if already_small and not force:
                skipped += 1
                continue

            if img.mode != 'RGB':
                img = img.convert('RGB')
            img.thumbnail((AVATAR_MAX_EDGE, AVATAR_MAX_EDGE), Image.LANCZOS)
            buf = BytesIO()
            img.save(buf, format='JPEG', quality=AVATAR_JPEG_QUALITY, optimize=True)
            after = buf.tell()

            saved_pct = (1 - after / before) * 100 if before else 0
            self.stdout.write(
                f"  {user.email}: {w}x{h} {before/1024:.0f}KB -> "
                f"max{AVATAR_MAX_EDGE} {after/1024:.0f}KB ({saved_pct:.0f}% smaller)"
            )
            if dry:
                continue

            buf.seek(0)
            base = field.name.rsplit('/', 1)[-1].rsplit('.', 1)[0]
            field.save(f'{base}.jpg', ContentFile(buf.read()), save=False)
            user.save(update_fields=['avatar'])
            changed += 1

        verb = "would change" if dry else "changed"
        self.stdout.write(self.style.SUCCESS(
            f"Done: {changed} {verb}, {skipped} already small, {failed} failed."
        ))
