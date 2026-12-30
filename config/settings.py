"""Settings. Defaults suit local development; override with environment variables."""

import os
from pathlib import Path

from django.contrib.messages import constants as message_levels
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("LMS_DEBUG", "1") == "1"

SECRET_KEY = os.environ.get("LMS_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Set LMS_SECRET_KEY when LMS_DEBUG is off.")
    SECRET_KEY = "insecure-local-development-key"

ALLOWED_HOSTS = [h for h in os.environ.get("LMS_ALLOWED_HOSTS", "").split(",") if h]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "audit",
    "identity",
    "files",
    "courses",
    "deadlines",  # before announcements, so that it comes first on the dashboard
    "announcements",
    "forums",
    "assignments",
    "quizzes",
    "grading",
    "completion",  # after announcements, so that progress comes right above the content
    "notifications",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Every page needs sign-in unless its view is marked login_not_required.
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

if not DEBUG:
    # Serves STATIC_ROOT, filled by collectstatic. In development runserver does this.
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("LMS_DB_NAME", "lms"),
        "USER": os.environ.get("LMS_DB_USER", "lms"),
        "PASSWORD": os.environ.get("LMS_DB_PASSWORD", "lms"),
        "HOST": os.environ.get("LMS_DB_HOST", "localhost"),
        "PORT": os.environ.get("LMS_DB_PORT", "5432"),
    }
}

AUTH_USER_MODEL = "identity.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{name}"}
    for name in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]
# The name is stored in "name", which Django does not check by default.
AUTH_PASSWORD_VALIDATORS[0]["OPTIONS"] = {"user_attributes": ("name", "email")}

# The start of links in notifications, which are sent without a page request.
SITE_URL = os.environ.get("LMS_SITE_URL", "").rstrip("/")
if not SITE_URL and DEBUG:
    SITE_URL = "http://localhost:8000"
elif not SITE_URL:
    host = ALLOWED_HOSTS[0].lstrip(".") if ALLOWED_HOSTS else ""
    if host in ("", "*", "localhost", "127.0.0.1", "[::1]"):
        raise ImproperlyConfigured(
            "Set LMS_SITE_URL to the address of the site, such as https://lms.example.com. "
            "The first of LMS_ALLOWED_HOSTS cannot be used for links in emails."
        )
    SITE_URL = f"https://{host}"
if not SITE_URL.startswith(("https://", "http://")):
    raise ImproperlyConfigured("LMS_SITE_URL must start with https:// or http://.")

# How many web servers pass requests on to the site. With the wrong number, visitors
# can fake the network address by which sign-in attempts are limited.
PROXY_COUNT = int(os.environ.get("LMS_PROXY_COUNT", "0"))

# Outside development the site must be served over HTTPS, or sign-in fails.
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

# Lifetime of both password reset and new account links.
PASSWORD_RESET_TIMEOUT = 3 * 24 * 60 * 60

# In development, emails are printed to the console.
EMAIL_BACKEND = (
    "django.core.mail.backends.console.EmailBackend"
    if DEBUG
    else "django.core.mail.backends.smtp.EmailBackend"
)
EMAIL_HOST = os.environ.get("LMS_EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("LMS_EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.environ.get("LMS_EMAIL_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("LMS_EMAIL_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("LMS_EMAIL_TLS", "0") == "1"
EMAIL_TIMEOUT = 10  # seconds; invitations are sent while the page loads
# Whether password resets wait for `manage.py send_emails`. Otherwise they are sent at
# once, which makes the page slower for addresses that have an account.
QUEUE_EMAILS = os.environ.get("LMS_QUEUE_EMAILS", "0" if DEBUG else "1") == "1"
# Also for invitations to many people. Only in development, where emails are just printed. Elsewhere there can be many, and
# a slow mail server would hold up the page.
SEND_NOTIFICATIONS_AT_ONCE = DEBUG and not QUEUE_EMAILS
DEFAULT_FROM_EMAIL = os.environ.get("LMS_EMAIL_FROM", "lms@localhost")

# Bootstrap calls its error style "danger".
MESSAGE_TAGS = {message_levels.ERROR: "danger"}

LANGUAGE_CODE = "en-us"
# Dates are stored in UTC, but shown and entered in this time zone.
TIME_ZONE = os.environ.get("LMS_TIME_ZONE", "Europe/Istanbul")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Uploads are private. There is no MEDIA_URL: every download goes through a view
# that checks permission, so never let a web server publish this folder.
MEDIA_ROOT = os.environ.get("LMS_MEDIA_ROOT", BASE_DIR / "media")
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"file_permissions_mode": 0o600},
    },
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
