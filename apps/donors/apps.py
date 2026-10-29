"""Donors app config."""

from django.apps import AppConfig


class DonorsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.donors"
    verbose_name = "Donors"
