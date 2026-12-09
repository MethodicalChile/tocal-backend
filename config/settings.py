import os
import sys
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / ".env.local", override=True)
IS_TEST = "test" in sys.argv
DEBUG = os.getenv("DJANGO_DEBUG", "0") == "1" or IS_TEST
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or os.getenv("BETTER_AUTH_SECRET")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured(
            "Configura DJANGO_SECRET_KEY o usa DJANGO_DEBUG=1 para desarrollo local."
        )
    SECRET_KEY = "django-insecure-local-development-only-tocal"
ALLOWED_HOSTS = os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1],testserver").split(",")
CSRF_TRUSTED_ORIGINS = [x for x in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if x]
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",

    "intranet",
    "apps.authorization.apps.AuthorizationConfig",
    "apps.documents.apps.DocumentsConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.authorization.request_cache.PermissionCacheMiddleware",
    "intranet.security.PrivateNoCacheMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
use_sqlite = os.getenv("DJANGO_USE_SQLITE", "0") == "1"
database_url = (
    f"sqlite:///{BASE_DIR / 'db.sqlite3'}"
    if use_sqlite
    else os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'db.sqlite3'}" if DEBUG else "")
)
if not database_url:
    raise ImproperlyConfigured("DATABASE_URL es obligatorio con DJANGO_DEBUG=0.")
if not DEBUG and not database_url.startswith(("postgres://", "postgresql://")):
    raise ImproperlyConfigured("Producción requiere PostgreSQL (Supabase).")
DATABASES = {"default": dj_database_url.parse(database_url, conn_max_age=0)}
if "test" in sys.argv and os.getenv("DJANGO_TEST_USE_PROD_DB", "0") != "1":
    DATABASES["default"] = {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
elif DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    DATABASES["default"].setdefault("OPTIONS", {})["timeout"] = 30
elif DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql":
    db_host = DATABASES["default"].get("HOST") or ""
    if db_host.startswith("db.") and db_host.endswith(".supabase.co") and os.getenv("SUPABASE_DIRECT_IPV6", "0") != "1":
        project_ref = db_host[len("db."):-len(".supabase.co")]
        pooler_host = os.getenv("SUPABASE_POOLER_HOST", "aws-1-sa-east-1.pooler.supabase.com")
        DATABASES["default"]["HOST"] = pooler_host
        DATABASES["default"]["PORT"] = int(os.getenv("SUPABASE_POOLER_PORT", "5432"))
        db_user = DATABASES["default"].get("USER") or "postgres"
        if "." not in db_user:
            DATABASES["default"]["USER"] = f"{db_user}.{project_ref}"
    DATABASES["default"].setdefault("OPTIONS", {})["sslmode"] = os.getenv("DB_SSLMODE", "require")
    # DB_CONN_MAX_AGE reutiliza conexiones con el session pooler. El transaction pooler (6543)
    # no admite prepared statements ni cursores con nombre.
    if int(DATABASES["default"].get("PORT") or 0) == 6543:
        DATABASES["default"]["OPTIONS"]["prepare_threshold"] = None
        DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True
    DATABASES["default"]["CONN_MAX_AGE"] = int(os.getenv("DB_CONN_MAX_AGE", "0"))
    DATABASES["default"]["CONN_HEALTH_CHECKS"] = DATABASES["default"]["CONN_MAX_AGE"] > 0
AUTH_USER_MODEL = "intranet.User"
AUTHENTICATION_BACKENDS = ["intranet.auth.EmailBackend"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{v}"}
    for v in [
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    ]
]
LOGIN_URL = "/login"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login"
LANGUAGE_CODE = "es-cl"
TIME_ZONE = "America/Santiago"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Los CSS, JS, iconos y logos públicos son responsabilidad del frontend.
STATICFILES_DIRS = []
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
MEDIA_ROOT = Path(os.getenv("STORAGE_DIR", str(BASE_DIR / "storage"))).resolve()
STORAGE_BACKEND = "local" if ("test" in sys.argv and os.getenv("DJANGO_TEST_USE_SUPABASE", "0") != "1") else os.getenv("STORAGE_BACKEND", "local")
SUPABASE_URL = os.getenv("SUPABASE_URL", "")
# Preferir claves sb_secret_* modernas; service_role JWT solo por compatibilidad.
SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY", "")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
SUPABASE_STORAGE_KEY = (
    SUPABASE_SECRET_KEY if SUPABASE_SECRET_KEY and not SUPABASE_SECRET_KEY.startswith("REEMPLAZAR")
    else SUPABASE_SERVICE_ROLE_KEY
)
SUPABASE_STORAGE_BUCKET = os.getenv("SUPABASE_STORAGE_BUCKET", "tocal-privado")


PRIVACY_CONTACT_EMAIL = os.getenv("PRIVACY_CONTACT_EMAIL", "privacidad@tocal.cl")
if not DEBUG and STORAGE_BACKEND != "supabase":
    raise ImproperlyConfigured("Producción requiere STORAGE_BACKEND=supabase para evitar pérdida de fotos y PDF.")
if STORAGE_BACKEND not in ("local", "supabase"):
    raise ImproperlyConfigured("STORAGE_BACKEND debe ser local o supabase.")
# Los archivos privados requieren sesión y permiso sobre la obra.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 0 if DEBUG else 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_HSTS_PRELOAD = not DEBUG
DATA_UPLOAD_MAX_MEMORY_SIZE = 30 * 1024 * 1024
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Protección por defecto. En producción configurar dominio, TLS y cabeceras del proxy.
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "no-referrer"
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
_inactivity_minutes_env = os.getenv("SESSION_INACTIVITY_TIMEOUT_MINUTES")
SESSION_INACTIVITY_TIMEOUT_SECONDS = int(
    os.getenv(
        "SESSION_INACTIVITY_TIMEOUT_SECONDS",
        str(int(float(_inactivity_minutes_env) * 60)) if _inactivity_minutes_env else "300",
    )
)
SESSION_INACTIVITY_WARNING_SECONDS = int(os.getenv("SESSION_INACTIVITY_WARNING_SECONDS", "10"))
# La actividad de sesión se guarda como mucho cada SESSION_ACTIVITY_WRITE_SECONDS.
SESSION_ACTIVITY_WRITE_SECONDS = int(os.getenv("SESSION_ACTIVITY_WRITE_SECONDS", "15"))
SESSION_COOKIE_AGE = int(os.getenv(
    "SESSION_COOKIE_AGE",
    str(max(SESSION_INACTIVITY_TIMEOUT_SECONDS, 300) + SESSION_ACTIVITY_WRITE_SECONDS),
))
SESSION_SAVE_EVERY_REQUEST = False
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if os.getenv("TRUST_PROXY_HEADERS", "0") == "1" else None

DOCUMENTS_PRIVATE_ROOT = MEDIA_ROOT / "private" / "documents"


DOCUMENTS_MAX_FILE_SIZE = 10 * 1024 * 1024

if not DEBUG:
    if (
        SECRET_KEY.startswith(("REEMPLAZAR", "django-insecure"))
        or len(SECRET_KEY) < 40
    ):
        raise ImproperlyConfigured(
            "Genera DJANGO_SECRET_KEY largo y aleatorio para producción."
        )

    if STORAGE_BACKEND != "supabase":
        raise ImproperlyConfigured(
            "Producción requiere STORAGE_BACKEND=supabase."
        )

    if (
        not SUPABASE_URL.startswith("https://")
        or not SUPABASE_STORAGE_KEY
        or SUPABASE_STORAGE_KEY.startswith("REEMPLAZAR")
    ):
        raise ImproperlyConfigured(
            "Configura las credenciales privadas de Supabase."
        )

from django.db.backends.signals import connection_created
from django.dispatch import receiver

@receiver(connection_created)
def configure_sqlite_pragmas(sender, connection, **kwargs):
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode = WAL;")
            cursor.execute("PRAGMA synchronous = NORMAL;")
            cursor.execute("PRAGMA busy_timeout = 30000;")
