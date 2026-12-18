import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get("DEBUG", "false").strip().lower() in {"1", "true", "yes", "on"}
SECRET_KEY = os.environ.get("PLATESYNC_SECRET_KEY") or os.environ.get("RASHAM_SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Set PLATESYNC_SECRET_KEY before running in production.")
    SECRET_KEY = "rasham-local-development-only-key-change-for-production"
if not DEBUG and len(SECRET_KEY.encode("utf-8")) < 32:
    raise ImproperlyConfigured("PLATESYNC_SECRET_KEY must be at least 32 bytes in production.")

raw_allowed_hosts = os.environ.get("ALLOWED_HOSTS")
if raw_allowed_hosts is None:
    if not DEBUG:
        raise ImproperlyConfigured("Set ALLOWED_HOSTS before running in production.")
    ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
else:
    ALLOWED_HOSTS = [host.strip() for host in raw_allowed_hosts.split(",") if host.strip()]
if not DEBUG and (not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS):
    raise ImproperlyConfigured("Production ALLOWED_HOSTS must list specific hostnames.")

EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "true").strip().lower() in {"1", "true", "yes", "on"}
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "false").strip().lower() in {"1", "true", "yes", "on"}
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "")
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "core",
]
MIDDLEWARE = [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages"]},
}]
database_url = os.environ.get("DATABASE_URL")
database_port = None
DISABLE_SERVER_SIDE_CURSORS = False
if database_url:
    try:
        parsed_database_url = urlsplit(database_url)
        if parsed_database_url.scheme not in {"postgres", "postgresql"}:
            raise ValueError("DATABASE_URL must use the postgres or postgresql scheme.")
        if not parsed_database_url.hostname or not parsed_database_url.path.strip("/"):
            raise ValueError("DATABASE_URL must include a host and database name.")
        database_port = parsed_database_url.port
    except ValueError as exc:
        raise ImproperlyConfigured(f"Invalid DATABASE_URL: {exc}") from exc

    database_query = parse_qs(parsed_database_url.query)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed_database_url.path.lstrip("/")),
            "USER": unquote(parsed_database_url.username or ""),
            "PASSWORD": unquote(parsed_database_url.password or ""),
            "HOST": parsed_database_url.hostname,
            "PORT": database_port or "",
            "CONN_MAX_AGE": 300,
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": {
                "sslmode": database_query.get("sslmode", ["require"])[0],
                **({"prepare_threshold": None} if database_port == 6543 else {}),
            },
        }
    }
    DISABLE_SERVER_SIDE_CURSORS = database_port == 6543
else:
    if not DEBUG:
        raise ImproperlyConfigured("Set DATABASE_URL to Supabase PostgreSQL before running in production.")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            "OPTIONS": {"timeout": 20},
        }
    }
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
TIME_ZONE = "Asia/Dhaka"
USE_TZ = True
STATIC_URL = "static/"
