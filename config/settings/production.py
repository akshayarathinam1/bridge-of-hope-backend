"""Production settings for Render.com deployment."""

import sentry_sdk
from decouple import config
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.celery import CeleryIntegration
from .base import *  # noqa

DEBUG = False

# Hidden in production unless switched on explicitly, even if the DEBUG env var was left True.
DJANGO_ADMIN_ENABLED = config("DJANGO_ADMIN_ENABLED", default=False, cast=bool)
API_DOCS_ENABLED = config("API_DOCS_ENABLED", default=False, cast=bool)

# Development settings open CORS to every site; make sure nothing carries that over.
CORS_ALLOW_ALL_ORIGINS = False

# Render sets RENDER_EXTERNAL_HOSTNAME (e.g. bridge-of-hope-api.onrender.com); allow it automatically.
RENDER_EXTERNAL_HOSTNAME = config("RENDER_EXTERNAL_HOSTNAME", default="")
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:  # noqa: F405
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)  # noqa: F405

# Form POSTs (e.g. the Django admin login) are accepted from the Render host and any custom domain.
CSRF_TRUSTED_ORIGINS = [
    f"https://{host}" for host in ALLOWED_HOSTS  # noqa: F405
    if host and host not in ("localhost", "127.0.0.1")
]

# Refuse to start with a missing, placeholder or short secret key, or a wildcard host.
if len(SECRET_KEY) < 32 or SECRET_KEY.startswith(("your-", "django-insecure", "change")):  # noqa: F405
    raise RuntimeError("DJANGO_SECRET_KEY is missing or too weak for production (use 50 random characters).")
if "*" in ALLOWED_HOSTS:  # noqa: F405
    raise RuntimeError("ALLOWED_HOSTS must list the real host names in production, not '*'.")

# Razorpay: all three values or none (none = online payments off, bank transfer only).
# A half-set or placeholder config would let the site take payments it can't verify,
# so refuse to start; Render then keeps the previous deploy running.
_razorpay = {
    "RAZORPAY_KEY_ID": RAZORPAY_KEY_ID,  # noqa: F405
    "RAZORPAY_KEY_SECRET": RAZORPAY_KEY_SECRET,  # noqa: F405
    "RAZORPAY_WEBHOOK_SECRET": RAZORPAY_WEBHOOK_SECRET,  # noqa: F405
}
if any(_razorpay.values()):
    _bad = [
        name for name, value in _razorpay.items()
        if not value or value.startswith(("your_", "your-", "rzp_test_xxxx")) or len(value) < 12
    ]
    if _bad:
        raise RuntimeError(f"Razorpay is only partly configured; missing or placeholder: {', '.join(_bad)}.")
    if not RAZORPAY_KEY_ID.startswith(("rzp_live_", "rzp_test_")):  # noqa: F405
        raise RuntimeError("RAZORPAY_KEY_ID should start with rzp_live_ (or rzp_test_ for a staging setup).")
    if RAZORPAY_KEY_SECRET == RAZORPAY_WEBHOOK_SECRET:  # noqa: F405
        raise RuntimeError("RAZORPAY_WEBHOOK_SECRET must be its own secret, not the API key secret.")
del _razorpay

# ---------------------------------------------------------------------------
# Security Headers
# ---------------------------------------------------------------------------
SECURE_SSL_REDIRECT = True
# Render's health checker calls the app over plain HTTP; let /health/ answer instead of redirecting.
SECURE_REDIRECT_EXEMPT = [r"^health/$"]
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

# Render sits behind exactly one proxy. Without this, DRF throttles key on the
# whole client-supplied X-Forwarded-For header, so anyone can bypass the
# donation / contact rate limits by sending a random header.
REST_FRAMEWORK = {**REST_FRAMEWORK, "NUM_PROXIES": config("NUM_PROXIES", default=1, cast=int)}

# ---------------------------------------------------------------------------
# Database (Supabase PostgreSQL)
# ---------------------------------------------------------------------------
# DATABASE_URL should be Supabase's session pooler (port 5432); its direct host is
# IPv6-only, which Render can't reach. Always encrypt the connection.
DATABASES["default"]["OPTIONS"]["sslmode"] = "require"  # noqa: F405

# ---------------------------------------------------------------------------
# Background work without Redis (Render free has no worker)
# ---------------------------------------------------------------------------
# With no REDIS_URL, Celery tasks (receipt + admin emails) run inline in the web request
# and the cache lives in the database table `django_cache` (shared by all gunicorn workers,
# which OTP codes, donation idempotency locks and throttling rely on). Run
# `python manage.py createcachetable` once after deploy. Set REDIS_URL to switch back to
# a real broker/cache and a separate worker.
if not config("REDIS_URL", default=""):
    CELERY_TASK_ALWAYS_EAGER = True
    CELERY_TASK_EAGER_PROPAGATES = False  # a failed email must never fail the donation/webhook
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.db.DatabaseCache",
            "LOCATION": "django_cache",
        }
    }
    EMAIL_TIMEOUT = 10  # don't let a slow SMTP server hang the request

# ---------------------------------------------------------------------------
# File Storage (AWS S3 / Cloudflare R2)
# ---------------------------------------------------------------------------
# DEFAULT_FILE_STORAGE was removed in Django 5.1 and is silently ignored, which
# left receipts on the server's local (ephemeral) disk. Use the STORAGES API.
STORAGES = {
    "default": {
        "BACKEND": "storages.backends.s3boto3.S3Boto3Storage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}
AWS_ACCESS_KEY_ID = config("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = config("AWS_SECRET_ACCESS_KEY")
AWS_STORAGE_BUCKET_NAME = config("AWS_STORAGE_BUCKET_NAME")
AWS_S3_ENDPOINT_URL = config("AWS_S3_ENDPOINT_URL", default=None)
AWS_S3_REGION_NAME = config("AWS_S3_REGION_NAME", default="auto")
AWS_DEFAULT_ACL = "private"
AWS_S3_FILE_OVERWRITE = False
AWS_QUERYSTRING_AUTH = True
AWS_QUERYSTRING_EXPIRE = 3600  # 1 hour signed URL expiry

# ---------------------------------------------------------------------------
# Production Logging
# ---------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "()": "pythonjsonlogger.jsonlogger.JsonFormatter",
            "format": "%(asctime)s %(name)s %(levelname)s %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
        "apps": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "celery": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}

# ---------------------------------------------------------------------------
# Sentry Error Monitoring
# ---------------------------------------------------------------------------
SENTRY_DSN = config("SENTRY_DSN", default="")
if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[
            DjangoIntegration(transaction_style="url"),
            CeleryIntegration(),
        ],
        traces_sample_rate=0.2,  # 20% of requests
        send_default_pii=False,   # Never send PII to Sentry
        environment="production",
    )
