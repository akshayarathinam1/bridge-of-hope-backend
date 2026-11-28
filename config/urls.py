"""
Bridge of Hope Foundation - Main URL Configuration
"""

from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView, SpectacularRedocView

from .health import health

# Customize admin
admin.site.site_header = "Bridge of Hope Foundation"
admin.site.site_title = "BH Foundation Admin"
admin.site.index_title = "Administration Dashboard"

urlpatterns = [
    # Health check (uptime monitor)
    path("health/", health),

    # API v1
    path("api/v1/", include([
        # Auth
        path("auth/", include("apps.accounts.urls")),

        # Donations & Payments
        path("donations/", include("apps.donations.urls")),

        # Campaigns / Causes
        path("campaigns/", include("apps.campaigns.urls")),

        # Receipts (80G)
        path("receipts/", include("apps.receipts.urls")),

        # CMS content (public, read-only)
        path("content/", include("apps.content.urls")),

        # Contact / CSR form
        path("inquiries/", include("apps.inquiries.urls")),

        # Razorpay Webhooks (no auth, signature-verified)
        path("webhooks/", include("apps.webhooks.urls")),

        # Admin dashboard API (JWT, staff only)
        path("admin/", include("apps.admin_api.urls")),
    ])),

]

# Django's built-in admin signs in with a password only, skipping the emailed-code sign-in the
# dashboard uses, so it is off in production unless DJANGO_ADMIN_ENABLED=True. DJANGO_ADMIN_PATH
# moves it somewhere hard to guess.
if settings.DJANGO_ADMIN_ENABLED:
    urlpatterns.append(path(settings.DJANGO_ADMIN_PATH, admin.site.urls))

# API docs list every endpoint; off in production unless API_DOCS_ENABLED=True.
if settings.API_DOCS_ENABLED:
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
        path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    ]

# Serve media in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
