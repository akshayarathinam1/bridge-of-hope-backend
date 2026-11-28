"""Celery application configuration."""

import os
from celery import Celery

# Same default as wsgi.py: a worker started without DJANGO_SETTINGS_MODULE must never fall back
# to development settings (DEBUG on, CORS open to every site). Locally, tasks run inline anyway.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

app = Celery("bridge_of_hope")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
