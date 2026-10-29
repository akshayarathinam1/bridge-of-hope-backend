"""Inquiries URL configuration."""

from django.urls import path
from . import views

app_name = "inquiries"

urlpatterns = [
    path("", views.InquiryCreateView.as_view(), name="inquiry-create"),
]
