"""Receipts URL configuration."""

from django.urls import path
from . import views

app_name = "receipts"

urlpatterns = [
    # Public: keyed by a secret token. Receipt numbers contain "/" and are sequential,
    # so they are neither URL-safe nor safe to expose as a download key.
    path("download/<str:access_token>/", views.ReceiptDownloadView.as_view(), name="receipt-download"),
]
