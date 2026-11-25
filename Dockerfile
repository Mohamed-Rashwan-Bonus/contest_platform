# Contest Platform - production image (Django + waitress + whitenoise)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    DEBUG=0 \
    ALLOWED_HOSTS=*

WORKDIR /app

# Install dependencies first so Docker can cache this layer
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Collect static files at build time (no external network needed)
RUN python manage.py collectstatic --noinput

EXPOSE 8000

# Migrate on start, then serve with waitress (works on Windows/Linux, no gunicorn needed)
CMD ["sh", "-c", "python manage.py migrate --noinput && waitress-serve --listen=0.0.0.0:8000 --threads=8 contest.wsgi:application"]
