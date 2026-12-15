#!/bin/bash
set -e

echo "=== PassMark Online Local Server ==="

echo "Waiting for PostgreSQL at $DB_HOST:$DB_PORT..."
until nc -z "${DB_HOST:-postgres}" "${DB_PORT:-5432}"; do
  sleep 0.5
done
echo "PostgreSQL ready."

echo "Waiting for Redis..."
until nc -z redis 6379; do
  sleep 0.5
done
echo "Redis ready."

echo "Running migrations..."
python manage.py migrate --noinput

echo "Collecting static files..."
python manage.py collectstatic --noinput --clear 2>/dev/null || python manage.py collectstatic --noinput

echo "Creating superuser if not exists..."
python manage.py shell -c "
import os
from apps.accounts.models import User
email = os.getenv('DJANGO_SUPERUSER_EMAIL', 'admin@passmark.local')
password = os.getenv('DJANGO_SUPERUSER_PASSWORD', '')
if User.objects.filter(email=email).exists():
    print(f'Superuser already exists: {email}')
elif not password:
    # Never fall back to a built-in password (it would be public in the repo).
    print('WARNING: DJANGO_SUPERUSER_PASSWORD is not set; skipping superuser creation.')
else:
    User.objects.create_superuser(
        email=email,
        password=password,
        first_name='Admin',
        last_name='PassMark',
        role='superadmin',
    )
    print(f'Superuser created: {email}')
"

echo "Loading fixtures..."
python manage.py loaddata fixtures/initial_data.json 2>/dev/null || echo "No fixtures found, skipping."

echo "Starting server..."
exec "$@"
