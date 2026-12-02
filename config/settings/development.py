"""Development settings - local PostgreSQL (DATABASE_URL), with an optional SQLite fallback."""

from pathlib import Path
from .base import *  # noqa

DEBUG = True

# ── Database ──────────────────────────────────────────────────────────────────
# By default the PostgreSQL DATABASES from base.py is used (DATABASE_URL in .env).
# Set USE_SQLITE=True to fall back to the old db.sqlite3 file, e.g. to dump its
# data before loading it into PostgreSQL.
if config("USE_SQLITE", default=False, cast=bool):  # noqa: F405
    BASE_DIR_DEV = Path(__file__).resolve().parent.parent.parent
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR_DEV / "db.sqlite3",
        }
    }

# Use console email in development: sign-in codes are printed in the runserver log.
# Set SEND_EMAIL_VIA_RESEND=True in .env (with RESEND_API_KEY) to email them for real.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
SEND_EMAIL_VIA_RESEND = config("SEND_EMAIL_VIA_RESEND", default=False, cast=bool)  # noqa: F405

# Use in-memory cache in development (no Redis required)
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }
}

# Relaxed CORS and ALLOWED_HOSTS for local development (including mobile/LAN testing)
ALLOWED_HOSTS = ["*"]
CORS_ALLOW_ALL_ORIGINS = True

# Use local file storage instead of S3 in dev (Django 4.2+ STORAGES API)
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}

# Disable throttling in dev — no Redis needed
REST_FRAMEWORK = {
    **REST_FRAMEWORK,  # inherit all base settings
    "DEFAULT_THROTTLE_CLASSES": [],  # no throttling in dev
    "DEFAULT_THROTTLE_RATES": {},
}

# Run Celery tasks inline (no Redis broker needed in dev)
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# More verbose logging in development
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "apps": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": False,
        },
    },
}
