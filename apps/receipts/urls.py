"""Receipts URL configuration."""

from django.urls import path
from . import views

app_name = "receipts"

urlpatterns = [
    path("<str:receipt_number>/", views.ReceiptDetailView.as_view(), name="receipt-detail"),
    path("<str:receipt_number>/download/", views.ReceiptDownloadView.as_view(), name="receipt-download"),
]
