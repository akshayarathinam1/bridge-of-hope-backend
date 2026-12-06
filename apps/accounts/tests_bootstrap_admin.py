import os
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

User = get_user_model()


def run(**env):
    with mock.patch.dict(os.environ, env, clear=False):
        out = StringIO()
        call_command("ensure_dashboard_admin", stdout=out)
        return out.getvalue()


class EnsureDashboardAdminTests(TestCase):
    def test_does_nothing_when_unset(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ADMIN_BOOTSTRAP_EMAIL", None)
            call_command("ensure_dashboard_admin", stdout=StringIO())
        self.assertEqual(User.objects.count(), 0)

    def test_creates_owner_who_can_sign_in_by_code_only(self):
        run(ADMIN_BOOTSTRAP_EMAIL="owner@example.com", ADMIN_BOOTSTRAP_NAME="Ada Lovelace")
        user = User.objects.get(email="owner@example.com")
        self.assertTrue(user.is_staff and user.is_superuser and user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertEqual((user.first_name, user.last_name), ("Ada", "Lovelace"))

    def test_is_idempotent_and_reenables_an_existing_user(self):
        existing = User.objects.create_user(username="o", email="Owner@Example.com", is_active=False)
        run(ADMIN_BOOTSTRAP_EMAIL="owner@example.com")
        run(ADMIN_BOOTSTRAP_EMAIL="owner@example.com")
        self.assertEqual(User.objects.count(), 1)
        existing.refresh_from_db()
        self.assertTrue(existing.is_staff and existing.is_superuser and existing.is_active)
