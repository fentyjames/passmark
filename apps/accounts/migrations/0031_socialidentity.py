"""Google/Apple links get their own table; existing Google links
(User.metadata['google_sub']) are copied into it."""
import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def copy_google_links(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    SocialIdentity = apps.get_model('accounts', 'SocialIdentity')
    seen, rows = set(), []
    # Oldest first: if two accounts carry one Google ID, the original keeps it.
    for pk, email, meta in (User.objects.filter(metadata__has_key='google_sub').order_by('date_joined', 'pk')
                            .values_list('pk', 'email', 'metadata')):
        subject = str((meta or {}).get('google_sub') or '')[:255]
        if subject and subject not in seen:
            seen.add(subject)
            rows.append(SocialIdentity(user_id=pk, provider='google', subject=subject, email=email or ''))
    SocialIdentity.objects.bulk_create(rows, batch_size=500)


class Migration(migrations.Migration):

    dependencies = [('accounts', '0030_alter_loginsession_revoke_reason')]

    operations = [
        migrations.CreateModel(
            name='SocialIdentity',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('provider', models.CharField(choices=[('google', 'Google'), ('apple', 'Apple')], max_length=10)),
                ('subject', models.CharField(max_length=255)),
                ('email', models.EmailField(blank=True, max_length=254)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name='social_identities', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'social_identities',
                'ordering': ['provider'],
                'constraints': [
                    models.UniqueConstraint(fields=('provider', 'subject'), name='social_identity_subject_uniq'),
                    models.UniqueConstraint(fields=('user', 'provider'), name='social_identity_user_uniq'),
                ],
            },
        ),
        migrations.RunPython(copy_google_links, migrations.RunPython.noop),
    ]
