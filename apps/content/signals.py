"""
Refresh the public website as soon as its content changes.

The public site caches API content for 60 seconds. After any website content is saved or deleted
(from the admin dashboard, Django admin or a script), this calls the site's
POST /api/revalidate with the shared REVALIDATE_SECRET so the change shows at once.

It runs after the database transaction commits, on a background timer, so a slow or offline
public site never slows down or breaks a dashboard save. If the call fails, the site still
catches up within 60 seconds.

Then it bumps the content version (GET /api/v1/content/version/). Pages open on the public site
check that every few seconds and re-render when it changes, so visitors see edits without
reloading. It's bumped after the site refresh, so the re-render already gets the new content.
"""

import logging
import threading
import time

import requests
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import post_delete, post_save

from .models import (
    FAQ, AboutSection, Event, GalleryImage, HeroSection, ImpactStat, PolicyPage, Program, ProgramStat,
    TeamMember,
)

logger = logging.getLogger(__name__)

CONTENT_MODELS = (
    HeroSection, ImpactStat, AboutSection, TeamMember, Program, ProgramStat, GalleryImage, Event, FAQ,
    PolicyPage,
)

# Debounce: wait this long after the last change, then refresh once. A dashboard reorder saves
# two rows in separate requests; this sends one refresh after both are in.
DEBOUNCE_SECONDS = 1.0
CONTENT_VERSION_KEY = "content:version"
_lock = threading.Lock()
_timer: threading.Timer | None = None


def _ping_public_site(url: str, secret: str) -> None:
    try:
        response = requests.post(url, headers={"X-Revalidate-Secret": secret}, timeout=5)
        if response.status_code != 200:
            logger.warning("Public site refresh returned %s: %s", response.status_code, response.text[:200])
    except requests.RequestException as exc:
        logger.warning("Could not refresh the public site at %s: %s", url, exc)


def content_version() -> int:
    """The current content version; changes whenever website content does."""
    return cache.get(CONTENT_VERSION_KEY) or 0


def bump_content_version() -> None:
    cache.set(CONTENT_VERSION_KEY, time.time_ns(), timeout=None)


def _refresh(url: str, secret: str) -> None:
    if url and secret:
        _ping_public_site(url, secret)
    bump_content_version()


def _schedule_refresh() -> None:
    global _timer
    url, secret = settings.PUBLIC_SITE_REVALIDATE_URL, settings.REVALIDATE_SECRET
    with _lock:
        if _timer is not None:
            _timer.cancel()
        _timer = threading.Timer(DEBOUNCE_SECONDS, _refresh, args=(url, secret))
        _timer.daemon = True
        _timer.start()


def request_public_site_refresh(**kwargs) -> None:
    """Signal receiver: refresh the site once the change is committed (nothing if rolled back)."""
    transaction.on_commit(_schedule_refresh)


def connect() -> None:
    for model in CONTENT_MODELS:
        uid = f"public-site-refresh-{model.__name__}"
        post_save.connect(request_public_site_refresh, sender=model, dispatch_uid=f"{uid}-save")
        post_delete.connect(request_public_site_refresh, sender=model, dispatch_uid=f"{uid}-delete")
