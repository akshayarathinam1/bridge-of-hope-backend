"""
Base Django settings for Bridge of Hope Foundation backend.
All environments (development, production) inherit from this file.
"""

from pathlib import Path
from datetime import timedelta
import dj_database_url
from decouple import config, Csv

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------
SECRET_KEY = config("DJANGO_SECRET_KEY")
DEBUG = config("DEBUG", default=False, cast=bool)
ALLOWED_HOSTS = config("ALLOWED_HOSTS", default="localhost,127.0.0.1", cast=Csv())

# Django's own admin site and the Swagger/ReDoc API docs (config/urls.py). On by default only
# when DEBUG is on, so production hides them unless switched on explicitly.
DJANGO_ADMIN_ENABLED = config("DJANGO_ADMIN_ENABLED", default=DEBUG, cast=bool)
DJANGO_ADMIN_PATH = config("DJANGO_ADMIN_PATH", default="bh-admin/").strip("/") + "/"
API_DOCS_ENABLED = config("API_DOCS_ENABLED", default=DEBUG, cast=bool)

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",  # logout + BLACKLIST_AFTER_ROTATION
    "corsheaders",
    "django_filters",
    "django_celery_beat",
    "axes",
    "drf_spectacular",
    "storages",
]

LOCAL_APPS = [
    "apps.campaigns",
    "apps.donors",
    "apps.donations",
    "apps.receipts",
    "apps.webhooks",
    "apps.accounts",
    "apps.inquiries",
    "apps.content",
    "apps.admin_api",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # right after SecurityMiddleware
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "axes.middleware.AxesMiddleware",  # Must be after AuthenticationMiddleware
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "config.security.SecurityHeadersMiddleware",
]

ROOT_URLCONF = "config.urls"

# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------------
# Database (PostgreSQL)
# ---------------------------------------------------------------------------
# Render (and most hosts) hand out a single DATABASE_URL.
DATABASES = {
    "default": dj_database_url.config(
        default=config("DATABASE_URL", default="postgres://postgres@localhost:5432/bridge_of_hope"),
        # 60 suits Supabase's session pooler (5432). Use 0 on the transaction pooler (6543).
        conn_max_age=config("DB_CONN_MAX_AGE", default=60, cast=int),
        conn_health_checks=True,
        ssl_require=config("DB_SSL_REQUIRE", default=False, cast=bool),
    )
}
DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True  # needed if behind a transaction pooler
DATABASES["default"].setdefault("OPTIONS", {})["connect_timeout"] = 10

# ---------------------------------------------------------------------------
# Password Validation
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Internationalization
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static & Media Files
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticatedOrReadOnly",
    ],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "60/minute",
        "user": "200/minute",
        "donation": "10/minute",    # Strict limit for donate endpoint
        "contact": "5/minute",      # Strict limit for contact form
    },
    "DEFAULT_SCHEMA_CLASS": "config.schema.TaggedAutoSchema",  # one /api/docs/ section per topic
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "EXCEPTION_HANDLER": "config.exceptions.custom_exception_handler",
}

# ---------------------------------------------------------------------------
# JWT Settings
# ---------------------------------------------------------------------------
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=60),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "ALGORITHM": "HS256",
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------
# Public site and admin dashboard. Their URLs are also used to build links in emails.
FRONTEND_URL = config("FRONTEND_URL", default="http://localhost:3000").rstrip("/")
PRODUCTION_FRONTEND_URL = config("PRODUCTION_FRONTEND_URL", default="https://bh-foundations.vercel.app").rstrip("/")
ADMIN_URL = config("ADMIN_URL", default="http://localhost:3001").rstrip("/")

# After website content is saved, Django asks the public site to refresh at once
# (apps/content/signals.py). Empty URL = off; the site then catches up within 60 seconds.
# Never on during tests, so the suite doesn't call a running dev server.
import sys  # noqa: E402
PUBLIC_SITE_REVALIDATE_URL = "" if "test" in sys.argv else config("PUBLIC_SITE_REVALIDATE_URL", default="")
REVALIDATE_SECRET = config("REVALIDATE_SECRET", default="")

CORS_ALLOWED_ORIGINS = list(dict.fromkeys(
    [
        FRONTEND_URL,
        PRODUCTION_FRONTEND_URL,
        ADMIN_URL,
        "https://bhfoundations.com",
        "https://admin.bhfoundations.com",  # admin dashboard's own address
        "https://bridge-of-hope-m7p6.onrender.com",
    ]
    + config("EXTRA_CORS_ORIGINS", default="", cast=Csv())
))
CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https://.*\.onrender\.com$",
]
CORS_ALLOW_CREDENTIALS = True
# The public site sends an Idempotency-Key header with create-order.
from corsheaders.defaults import default_headers  # noqa: E402
CORS_ALLOW_HEADERS = (*default_headers, "idempotency-key")

# ---------------------------------------------------------------------------
# Celery
# ---------------------------------------------------------------------------
CELERY_BROKER_URL = config("REDIS_URL", default="redis://localhost:6379/0")
CELERY_RESULT_BACKEND = config("REDIS_URL", default="redis://localhost:6379/0")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "Asia/Kolkata"
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"
CELERY_TASK_ALWAYS_EAGER = False  # Set True in tests to run tasks synchronously
CELERY_TASK_SOFT_TIME_LIMIT = 120  # 2 minutes
CELERY_TASK_TIME_LIMIT = 180       # 3 minutes hard limit

# ---------------------------------------------------------------------------
# Cache (Redis)
# ---------------------------------------------------------------------------
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": config("REDIS_URL", default="redis://localhost:6379/1"),
    }
}

# ---------------------------------------------------------------------------
# Email (Resend)
# ---------------------------------------------------------------------------
# Sign-in codes go through the Resend API (apps/accounts/mailer.py). Other emails (receipts,
# enquiries) still use Django's EMAIL_BACKEND below, which is Resend SMTP with the same key.
RESEND_API_KEY = config("RESEND_API_KEY", default="")
SEND_EMAIL_VIA_RESEND = config("SEND_EMAIL_VIA_RESEND", default=bool(RESEND_API_KEY), cast=bool)

EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = "smtp.resend.com"
EMAIL_PORT = 465
EMAIL_USE_SSL = True
EMAIL_HOST_USER = "resend"
EMAIL_HOST_PASSWORD = RESEND_API_KEY
DEFAULT_FROM_EMAIL = config("DEFAULT_FROM_EMAIL", default="Bridge of Hope <info@bhfoundations.com>")
ADMIN_EMAIL = config("ADMIN_EMAIL", default="admin@bhfoundations.com")

# ---------------------------------------------------------------------------
# Razorpay
# ---------------------------------------------------------------------------
RAZORPAY_KEY_ID = config("RAZORPAY_KEY_ID", default="")
RAZORPAY_KEY_SECRET = config("RAZORPAY_KEY_SECRET", default="")
RAZORPAY_WEBHOOK_SECRET = config("RAZORPAY_WEBHOOK_SECRET", default="")

# Temporary manual bank-transfer donations (while Razorpay is not live).
# Turns on POST /donations/bank-transfer/ and /donations/<id>/bank-reference/.
BANK_TRANSFER_ENABLED = config("BANK_TRANSFER_ENABLED", default=False, cast=bool)

# ---------------------------------------------------------------------------
# Organization Info (used in 80G receipts)
# ---------------------------------------------------------------------------
ORG_NAME = config("ORG_NAME", default="Bridge of Hope Foundation")
ORG_PAN = config("ORG_PAN", default="")
ORG_80G_REG_NO = config("ORG_80G_REG_NO", default="")
ORG_12A_REG_NO = config("ORG_12A_REG_NO", default="")
ORG_DARPAN_ID = config("ORG_DARPAN_ID", default="")
ORG_ADDRESS = config("ORG_ADDRESS", default="")
ORG_PHONE = config("ORG_PHONE", default="")
ORG_EMAIL = config("ORG_EMAIL", default="info@bhfoundations.com")

# Minimum donation amount (in INR)
MIN_DONATION_AMOUNT = config("MIN_DONATION_AMOUNT", default=10, cast=int)  # INR; Razorpay's own minimum is 1
MAX_DONATION_AMOUNT = 10_00_000  # 10 lakh

# ---------------------------------------------------------------------------
# django-axes (Brute-force protection)
# ---------------------------------------------------------------------------
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=30)
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_PARAMETERS = ["ip_address", "username"]

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

# ---------------------------------------------------------------------------
# API Docs (drf-spectacular)
# ---------------------------------------------------------------------------
SPECTACULAR_SETTINGS = {
    "TITLE": "Bridge of Hope Foundation API",
    "DESCRIPTION": (
        "## Backend API for Bridge of Hope Foundation\n\n"
        "### Authentication\n"
        "1. `POST /api/v1/auth/otp/request/` with your email, then `POST /api/v1/auth/2fa/verify/` with the emailed code → copy the `access` token\n"
        "2. Click **Authorize** (🔒) above → paste the token only (Swagger adds `Bearer` for you)\n"
        "3. All protected endpoints are now unlocked\n\n"
        "### Sections\n"
        "- **Public site:** `auth`, `campaigns`, `donations`, `receipts`, `content`, `inquiries`\n"
        "- **Admin dashboard (JWT):** every section starting with `admin:`\n"
        "- **Razorpay:** `webhooks`\n"
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "CONTACT": {"email": "admin@bhfoundations.com"},
    "LICENSE": {"name": "Private"},
    # JWT Bearer auth button in Swagger UI
    "SECURITY": [{"bearerAuth": []}],
    "COMPONENTS": {
        "securitySchemes": {
            "bearerAuth": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "JWT",
                "description": "Get a token from POST /api/v1/auth/2fa/verify/ and paste only the token (no 'Bearer' prefix)",
            }
        }
    },
    "SWAGGER_UI_SETTINGS": {
        "persistAuthorization": True,       # Keep auth across page refresh
        "displayRequestDuration": True,     # Show response time
        "filter": True,                     # Search bar to filter endpoints
        "deepLinking": True,                # Permalink to each endpoint
        "defaultModelsExpandDepth": 2,
        "defaultModelExpandDepth": 2,
        "docExpansion": "none",             # Sections collapsed — click a topic to open it
    },
    "SWAGGER_UI_FAVICON_HREF": "https://bh-foundations.vercel.app/favicon.ico",
    # Several models have a `status` field with different choices — give each enum its own name
    "ENUM_NAME_OVERRIDES": {
        "DonationStatusEnum": "apps.donations.models.Donation.Status",
        "SubscriptionStatusEnum": "apps.donations.models.Subscription.Status",
        "CampaignStatusEnum": "apps.campaigns.models.Campaign.Status",
        "ReceiptStatusEnum": "apps.receipts.models.Receipt.Status",
        "InquiryStatusEnum": "apps.inquiries.models.Inquiry.Status",
        "EventStatusEnum": "apps.content.models.Event.Status",
    },
    # Section order on /api/docs/. Tags come from config.schema.TaggedAutoSchema.
    "TAGS": [
        {"name": "auth", "description": "Admin login, token refresh, logout, profile, password"},
        {"name": "campaigns", "description": "Public: fundraising causes and preset amounts"},
        {"name": "donations", "description": "Public: Razorpay checkout — create order, verify, status"},
        {"name": "receipts", "description": "Public: 80G receipt download by secret token"},
        {"name": "content", "description": "Public: CMS — hero, stats, about, team, programs, gallery, events, FAQs, policy pages"},
        {"name": "inquiries", "description": "Public: contact and CSR form"},
        {"name": "admin: dashboard", "description": "Admin: KPIs, recent donations, monthly trend"},
        {"name": "admin: donations", "description": "Admin: list, detail, CSV export, refunds"},
        {"name": "admin: subscriptions", "description": "Admin: monthly donors, cancel"},
        {"name": "admin: donors", "description": "Admin: donor list, history, CSV export"},
        {"name": "admin: receipts", "description": "Admin: 80G receipts — download, resend, regenerate"},
        {"name": "admin: campaigns", "description": "Admin: create and edit campaigns"},
        {"name": "admin: inquiries", "description": "Admin: contact form inbox"},
        {"name": "admin: content/hero", "description": "Admin: home page banners"},
        {"name": "admin: content/impact-stats", "description": "Admin: home page impact counters"},
        {"name": "admin: content/about", "description": "Admin: mission, vision, story, values"},
        {"name": "admin: content/team", "description": "Admin: team members and photos"},
        {"name": "admin: content/programs", "description": "Admin: the five program areas"},
        {"name": "admin: content/gallery", "description": "Admin: gallery photos (multipart upload)"},
        {"name": "admin: content/events", "description": "Admin: events"},
        {"name": "admin: content/faqs", "description": "Admin: FAQs"},
        {"name": "admin: content/pages", "description": "Admin: privacy, terms and refund pages"},
        {"name": "admin: users", "description": "SuperAdmin: dashboard user accounts and roles"},
        {"name": "webhooks", "description": "Razorpay webhook handler (signature-verified, not for manual use)"},
    ],
}
