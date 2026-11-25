# Contest Platform - production image (Django + waitress + whitenoise)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    DEBUG=0 \
    ALLOWED_HOSTS=localhost,127.0.0.1

WORKDIR /app

# Install dependencies first so Docker can cache this layer
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Collect static files at build time (no external network needed).
# SECRET_KEY هنا لمرحلة البناء فقط؛ المفتاح الحقيقي يُمرَّر وقت التشغيل ولا يدخل الصورة.
RUN ALLOW_SQLITE_PRODUCTION=1 SECRET_KEY=build-only-not-a-real-secret-key-0123456789 python manage.py collectstatic --noinput

# تشغيل بمستخدم عادي بدل root (/data = مكان قاعدة البيانات، و.cache للـ cache)
RUN useradd --system --create-home --uid 10001 app \
    && mkdir -p /data /app/.cache \
    && chown -R app:app /app /data
USER app

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

# Migrate on start, then serve with waitress (exec ensures graceful SIGTERM shutdown)
CMD ["sh", "-c", "python manage.py migrate --noinput && exec waitress-serve --listen=0.0.0.0:8000 --threads=${WEB_THREADS:-8} --connection-limit=${WEB_CONN_LIMIT:-200} contest.wsgi:application"]
