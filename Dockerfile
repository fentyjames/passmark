FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    libpq-dev \
    libmagic1 \
    libmagic-dev \
    curl \
    netcat-openbsd \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy project
COPY . .

# Collect static files
RUN python manage.py collectstatic --noinput

# Unprivileged runtime user. The entrypoint starts as root only to fix
# ownership of (possibly pre-existing, root-owned) volumes, then drops to
# this user via setpriv before migrations or the server run.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app \
    && mkdir -p /app/media /app/staticfiles /app/chroma_data /app/logs /app/private_media \
                /app/backups /app/recordings /var/log/passmark \
    && chown -R app:app /app/media /app/staticfiles /app/chroma_data /app/logs /app/private_media \
                        /app/backups /app/recordings /var/log/passmark

# Entrypoint
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
# ASGI (Channels/WebSockets) via gunicorn + uvicorn worker.
CMD ["gunicorn", "config.asgi:application", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8000", "--workers", "4"]
