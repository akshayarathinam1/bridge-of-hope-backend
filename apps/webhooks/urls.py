"""Webhooks URL configuration."""

from django.urls import path
from .views import RazorpayWebhookView

app_name = "webhooks"

urlpatterns = [
    path("razorpay/", RazorpayWebhookView.as_view(), name="razorpay-webhook"),
]
