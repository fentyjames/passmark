"""Management command to purge decommissioned legacy tables and migration rows for PassMark Online."""
from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection


SYSTEM_TABLES = {
    'django_migrations',
    'sqlite_sequence',
}


class Command(BaseCommand):
    help = 'Prune orphaned legacy LMS/offline tables and django_migrations rows after PassMark Online transformation.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--confirm',
            action='store_true',
            help='Execute DROP TABLE and DELETE FROM django_migrations (default is dry-run).',
        )

    def handle(self, *args, **options):
        confirm = bool(options.get('confirm'))
        active_app_labels = {cfg.label for cfg in apps.get_app_configs()}
        active_tables = set(SYSTEM_TABLES)
        for model in apps.get_models(include_auto_created=True):
            active_tables.add(model._meta.db_table)
            for m2m in model._meta.local_many_to_many:
                if m2m.remote_field.through:
                    active_tables.add(m2m.remote_field.through._meta.db_table)

        existing_tables = set(connection.introspection.table_names())
        orphan_tables = sorted(existing_tables - active_tables)

        with connection.cursor() as cursor:
            cursor.execute('SELECT DISTINCT app FROM django_migrations')
            all_mig_apps = {row[0] for row in cursor.fetchall()}
        orphan_mig_apps = sorted(all_mig_apps - active_app_labels)

        mode_str = 'EXECUTE' if confirm else 'DRY-RUN'
        self.stdout.write(
            f'PassMark Online legacy table pruner [{mode_str}]: '
            f'{len(orphan_tables)} legacy table(s), {len(orphan_mig_apps)} retired app migration group(s).'
        )

        if not confirm:
            for tbl in orphan_tables:
                self.stdout.write(f'  [dry-run] would drop table: {tbl}')
            for app_label in orphan_mig_apps:
                self.stdout.write(f'  [dry-run] would delete django_migrations for app: {app_label}')
            return

        vendor = connection.vendor
        with connection.cursor() as cursor:
            if vendor == 'sqlite':
                cursor.execute('PRAGMA foreign_keys = OFF;')
            try:
                for tbl in orphan_tables:
                    quoted = connection.ops.quote_name(tbl)
                    if vendor == 'postgresql':
                        cursor.execute(f'DROP TABLE IF EXISTS {quoted} CASCADE;')
                    else:
                        cursor.execute(f'DROP TABLE IF EXISTS {quoted};')
                    self.stdout.write(f'  dropped table: {tbl}')
                for app_label in orphan_mig_apps:
                    cursor.execute('DELETE FROM django_migrations WHERE app = %s', [app_label])
                    self.stdout.write(f'  purged django_migrations for app: {app_label}')
            finally:
                if vendor == 'sqlite':
                    cursor.execute('PRAGMA foreign_keys = ON;')

        self.stdout.write('PassMark Online legacy cleanup complete.')
