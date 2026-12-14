from django.db import migrations, models
from django.utils import timezone


def backfill(apps, schema_editor):
    """PIN children the waiting gate already let through count as accepted."""
    User = apps.get_model('accounts', 'User')
    try:
        ClassArmStudent = apps.get_model('curriculum', 'ClassArmStudent')
    except LookupError:
        return
    accepted = (ClassArmStudent.objects.exclude(status__in=('pending', 'rejected'))
                .values_list('student_id', flat=True))
    User.objects.filter(pin_login=True, pin_accepted_at__isnull=True, id__in=accepted).update(
        pin_accepted_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0014_user_username_pin_login"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="pin_accepted_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
