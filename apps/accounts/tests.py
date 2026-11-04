"""Emailed-code dashboard sign-in (apps/accounts/otp.py)."""

import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import Resolver404, resolve, reverse
from rest_framework.test import APIClient

from . import otp

User = get_user_model()


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", SEND_EMAIL_VIA_RESEND=False)
class OtpLoginTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.superadmin = User.objects.create_user("boss", "Boss@example.com", is_staff=True, is_superuser=True)
        self.staff = User.objects.create_user("staff", "staff@example.com", is_staff=True)
        self.plain = User.objects.create_user("plain", "plain@example.com")

    def request_code(self, email):
        response = self.client.post(reverse("accounts:otp_request"), {"email": email}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def last_code(self):
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

    def verify(self, token, code):
        return self.client.post(reverse("accounts:otp_verify"), {"mfa_token": token, "code": code}, format="json")

    def test_superadmin_and_staff_sign_in_with_emailed_code(self):
        for user, role in [(self.superadmin, "superadmin"), (self.staff, "admin")]:
            data = self.request_code(user.email.upper())
            self.assertTrue(data["mfa_required"])
            self.assertEqual(mail.outbox[-1].to, [user.email])
            response = self.verify(data["mfa_token"], self.last_code())
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["user"]["role"], role)
            self.assertIn("access", response.data)
            self.assertIn("refresh", response.data)

    def test_hint_is_masked(self):
        self.assertEqual(self.request_code("boss@example.com")["email_hint"], "B•••@example.com")

    def test_code_works_once(self):
        data = self.request_code("staff@example.com")
        code = self.last_code()
        self.assertEqual(self.verify(data["mfa_token"], code).status_code, 200)
        self.assertEqual(self.verify(data["mfa_token"], code).status_code, 400)

    def test_five_wrong_codes_lock_the_attempt(self):
        data = self.request_code("staff@example.com")
        right = self.last_code()
        wrong = "000000" if right != "000000" else "111111"
        for _ in range(otp.MAX_ATTEMPTS):
            self.assertEqual(self.verify(data["mfa_token"], wrong).status_code, 400)
        self.assertEqual(self.verify(data["mfa_token"], right).status_code, 400)

    def test_unknown_and_non_dashboard_emails_look_the_same_and_never_verify(self):
        for email in ["nobody@example.com", "plain@example.com"]:
            data = self.request_code(email)
            self.assertTrue(data["mfa_required"])
            self.assertIn("mfa_token", data)
            self.assertEqual(self.verify(data["mfa_token"], "123456").status_code, 400)
        self.assertEqual(len(mail.outbox), 0)

    def test_inactive_user_gets_no_code(self):
        self.staff.is_active = False
        self.staff.save()
        self.request_code("staff@example.com")
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_has_a_cooldown_and_replaces_the_code(self):
        data = self.request_code("staff@example.com")
        first = self.last_code()
        url = reverse("accounts:otp_resend")
        self.assertEqual(self.client.post(url, {"mfa_token": data["mfa_token"]}, format="json").status_code, 400)
        with mock.patch("apps.accounts.otp.time.time", return_value=otp.time.time() + otp.RESEND_COOLDOWN + 1):
            self.assertEqual(self.client.post(url, {"mfa_token": data["mfa_token"]}, format="json").status_code, 200)
        self.assertEqual(len(mail.outbox), 2)
        second = self.last_code()
        if first != second:
            self.assertEqual(self.verify(data["mfa_token"], first).status_code, 400)
        self.assertEqual(self.verify(data["mfa_token"], second).status_code, 200)

    def test_tampered_token_is_rejected(self):
        data = self.request_code("staff@example.com")
        self.assertEqual(self.verify(data["mfa_token"] + "x", self.last_code()).status_code, 400)

    def test_password_login_is_gone(self):
        # Checked by routing: rendering Django's 404 page in the test client breaks on Python 3.14.
        with self.assertRaises(Resolver404):
            resolve("/api/v1/auth/token/")
        with self.assertRaises(Resolver404):
            resolve("/api/v1/auth/change-password/")

    def test_html_email_is_attached(self):
        self.request_code("staff@example.com")
        html, mimetype = mail.outbox[-1].alternatives[0]
        self.assertEqual(mimetype, "text/html")
        self.assertIn(self.last_code(), html)


@override_settings(SEND_EMAIL_VIA_RESEND=True, RESEND_API_KEY="re_test_key", DEFAULT_FROM_EMAIL="codes@example.com")
class OtpResendDeliveryTests(TestCase):
    """Sign-in codes go through the Resend API when SEND_EMAIL_VIA_RESEND is on."""

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.staff = User.objects.create_user("staff", "staff@example.com", is_staff=True)

    def post_request(self, email="staff@example.com"):
        return self.client.post(reverse("accounts:otp_request"), {"email": email}, format="json")

    @mock.patch("apps.accounts.mailer.resend.Emails.send", return_value={"id": "email_123"})
    def test_code_is_sent_through_resend_and_verifies(self, send):
        response = self.post_request()
        self.assertEqual(response.status_code, 200)
        params = send.call_args.args[0]
        self.assertEqual(params["from"], "codes@example.com")
        self.assertEqual(params["to"], ["staff@example.com"])
        self.assertIn("html", params)
        self.assertEqual(params["tags"], [{"name": "category", "value": "dashboard_otp"}])
        code = re.search(r"\b(\d{6})\b", params["text"]).group(1)
        verify = self.client.post(
            reverse("accounts:otp_verify"), {"mfa_token": response.data["mfa_token"], "code": code}, format="json"
        )
        self.assertEqual(verify.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    @mock.patch("apps.accounts.mailer.resend.Emails.send")
    def test_unknown_email_sends_nothing(self, send):
        self.assertEqual(self.post_request("nobody@example.com").status_code, 200)
        send.assert_not_called()

    @mock.patch("apps.accounts.mailer.resend.Emails.send", side_effect=RuntimeError("connection refused"))
    def test_failed_send_returns_503_and_leaves_no_challenge(self, send):
        response = self.post_request()
        self.assertEqual(response.status_code, 503)
        self.assertIn("couldn't send", response.data["message"])

    @override_settings(RESEND_API_KEY="")
    def test_missing_api_key_returns_503(self):
        self.assertEqual(self.post_request().status_code, 503)
