import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-insecure-change-me')
DEBUG = os.environ.get('DEBUG', '1') == '1'
if not DEBUG and (SECRET_KEY.startswith(('dev-insecure', 'change-me')) or len(SECRET_KEY) < 32):
    raise ImproperlyConfigured(
        'SECRET_KEY غير آمن: عيّن متغير SECRET_KEY بقيمة عشوائية طويلة (32 حرف على الأقل) عند DEBUG=0.')
ALLOWED_HOSTS = [host.strip() for host in os.environ.get('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if host.strip()]
if not DEBUG and '*' in ALLOWED_HOSTS:
    raise ImproperlyConfigured('Use explicit ALLOWED_HOSTS in production; wildcard hosts are disabled.')
CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get('CSRF_TRUSTED_ORIGINS', '').split(',') if o]

# عدد الـ reverse proxies الموثوقين أمام التطبيق (0 = اتصال مباشر: نتجاهل X-Forwarded-For لأنه يُزوَّر بسهولة).
# PythonAnywhere / nginx واحد = 1.
NUM_PROXIES = int(os.environ.get('NUM_PROXIES', '0'))
# أقصى عدد محاولات دخول فاشلة من نفس الـ IP كل 5 دقائق (القاعة قد تشارك IP واحد).
LOGIN_FAIL_LIMIT = int(os.environ.get('LOGIN_FAIL_LIMIT', '300'))
DRAFT_RATE_LIMIT = int(os.environ.get('DRAFT_RATE_LIMIT', '60'))
SUBMIT_RATE_LIMIT = int(os.environ.get('SUBMIT_RATE_LIMIT', '20'))

# فعّل HTTPS=1 فقط لو الموقع يُخدَم فعلًا عبر https (وإلا لن تُرسل الكوكيز ولن يعمل الدخول).
if os.environ.get('HTTPS', '0') == '1':
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

INSTALLED_APPS = [
    'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'core',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'core.middleware.OperationalMiddleware',
]
ROOT_URLCONF = 'contest.urls'
WSGI_APPLICATION = 'contest.wsgi.application'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages']},
}]
def sqlite_database():
    return {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': os.environ.get('DB_PATH', str(BASE_DIR / 'db.sqlite3')),
        # IMMEDIATE serializes SQLite writes safely during local LAN operation.
        'OPTIONS': {'timeout': 20, 'transaction_mode': 'IMMEDIATE'},
    }


DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
if DATABASE_URL:
    parsed_db = urlparse(DATABASE_URL)
    if parsed_db.scheme not in ('postgres', 'postgresql'):
        raise ImproperlyConfigured('DATABASE_URL must use PostgreSQL (postgresql://...).')
    query = parse_qs(parsed_db.query)
    db_options = {key: values[-1] for key, values in query.items()
                  if key in ('sslmode', 'sslrootcert', 'sslcert', 'sslkey')}
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': unquote(parsed_db.path.lstrip('/')),
        'USER': unquote(parsed_db.username or ''),
        'PASSWORD': unquote(parsed_db.password or ''),
        'HOST': parsed_db.hostname or '',
        'PORT': str(parsed_db.port or ''),
        'CONN_MAX_AGE': 60,
        'OPTIONS': db_options,
    }}
elif DEBUG or os.environ.get('ALLOW_SQLITE_PRODUCTION', '0') == '1':
    # SQLite is the local development and explicitly opted-in LAN fallback.
    DATABASES = {'default': sqlite_database()}
else:
    raise ImproperlyConfigured(
        'Set DATABASE_URL for production PostgreSQL. For an isolated local LAN server only, '
        'set ALLOW_SQLITE_PRODUCTION=1.'
    )
CACHES = {'default': {
    'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
    'LOCATION': str(BASE_DIR / '.cache'),
}}
SESSION_ENGINE = 'django.contrib.sessions.backends.db'
SESSION_COOKIE_AGE = 60 * 60 * 24
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
LANGUAGE_CODE = 'ar'
TIME_ZONE = 'Africa/Cairo'
USE_TZ = True
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
WHITENOISE_USE_FINDERS = True
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage'},
}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'structured': {'format': '%(asctime)s %(levelname)s %(name)s %(message)s'},
    },
    'handlers': {
        'console': {'class': 'logging.StreamHandler', 'formatter': 'structured'},
    },
    'loggers': {
        'contest.request': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
    },
}
