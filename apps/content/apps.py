"""Content app config."""

from django.apps import AppConfig


class ContentConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.content"
    verbose_name = "Site Content (CMS)"

    def ready(self):
        from . import signals

        signals.connect()
