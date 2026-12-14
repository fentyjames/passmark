#!/bin/bash
set -e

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
if not User.objects.filter(email=os.getenv('DJANGO_SUPERUSER_EMAIL', 'admin@passmark.online')).exists():
    User.objects.create_superuser(
        email=os.getenv('DJANGO_SUPERUSER_EMAIL', 'admin@passmark.online'),
        password=os.getenv('DJANGO_SUPERUSER_PASSWORD', 'PassMark@2026!'),
        first_name='Admin',
        last_name='User',
        role='superadmin'
    )
    print('Superuser created')
else:
    print('Superuser already exists')
"

echo "Loading fixtures..."
python manage.py loaddata fixtures/initial_data.json 2>/dev/null || echo "No fixtures to load"

echo "Starting server..."
exec "$@"
