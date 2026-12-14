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
if not User.objects.filter(email=email).exists():
    User.objects.create_superuser(
        email=email,
        password=os.getenv('DJANGO_SUPERUSER_PASSWORD', 'PassMark@Local2026!'),
        first_name='Admin',
        last_name='PassMark',
        role='superadmin',
    )
    print(f'Superuser created: {email}')
else:
    print(f'Superuser already exists: {email}')
"

echo "Loading fixtures..."
python manage.py loaddata fixtures/initial_data.json 2>/dev/null || echo "No fixtures found, skipping."

echo "Starting server..."
exec "$@"
