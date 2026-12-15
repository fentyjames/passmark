#!/bin/bash
set -e

# Drop root: fix ownership of writable volumes (only entries not already owned
# by app, so large media trees aren't re-chowned on every start), then re-exec
# this script as the unprivileged app user.
if [ "$(id -u)" = "0" ] && id app >/dev/null 2>&1; then
  for d in /app/media /app/staticfiles /app/chroma_data /app/logs /app/private_media \
           /app/backups /app/recordings /var/log/passmark; do
    mkdir -p "$d"
    find "$d" \( ! -user app -o ! -group app \) -exec chown app:app {} + 2>/dev/null || true
  done
  exec setpriv --reuid=app --regid=app --init-groups "$0" "$@"
fi

# Worker containers (celery) share this entrypoint for the privilege drop but
# leave migrations / superuser bootstrap to the web container.
if [ "${PASSMARK_SKIP_BOOTSTRAP:-0}" = "1" ]; then
  exec "$@"
fi

echo "Waiting for PostgreSQL..."
while ! nc -z $DB_HOST $DB_PORT; do
  sleep 0.1
done
echo "PostgreSQL started"

echo "Waiting for Redis..."
while ! nc -z redis 6379; do
  sleep 0.1
done
echo "Redis started"

echo "Running migrations..."
python manage.py migrate --noinput

echo "Creating default superuser if not exists..."
python manage.py shell -c "
import os
from apps.accounts.models import User
email = os.getenv('DJANGO_SUPERUSER_EMAIL', 'admin@passmark.online')
password = os.getenv('DJANGO_SUPERUSER_PASSWORD', '')
if User.objects.filter(email=email).exists():
    print('Superuser already exists')
elif not password:
    # Never fall back to a built-in password: a fresh deploy with an
    # incomplete .env would otherwise ship a publicly-known superadmin.
    print('WARNING: DJANGO_SUPERUSER_PASSWORD is not set; skipping superuser creation. '
          'Set it in .env (or run createsuperuser) to bootstrap the first superadmin.')
else:
    User.objects.create_superuser(
        email=email,
        password=password,
        first_name='Admin',
        last_name='User',
        role='superadmin'
    )
    print('Superuser created')
"

echo "Loading fixtures..."
python manage.py loaddata fixtures/initial_data.json 2>/dev/null || echo "No fixtures to load"

echo "Starting server..."
exec "$@"
