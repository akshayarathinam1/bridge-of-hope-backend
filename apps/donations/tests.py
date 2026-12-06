"""Tests for the donate flow: create-order idempotency, verify, webhook, receipts."""

import hashlib
import hmac
import json
import shutil
import tempfile
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.campaigns.models import Campaign
from apps.donations.models import Donation, PaymentEvent, Subscription
from apps.donors.models import Donor
from apps.receipts.models import Receipt

KEY_SECRET = "test_key_secret"
WEBHOOK_SECRET = "test_webhook_secret"
MEDIA_ROOT = tempfile.mkdtemp()


def sign(message: str, secret: str = KEY_SECRET) -> str:
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


@override_settings(
    RAZORPAY_KEY_ID="rzp_test_key",
    RAZORPAY_KEY_SECRET=KEY_SECRET,
    RAZORPAY_WEBHOOK_SECRET=WEBHOOK_SECRET,
    MEDIA_ROOT=MEDIA_ROOT,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SEND_EMAIL_VIA_RESEND=False,
)
class DonateFlowTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.campaign = Campaign.objects.create(
            slug="education", name="Education", description="x", goal_paise=10_000_000,
        )
        self.order_body = {
            "full_name": "Asha Kumar",
            "email": "asha@example.com",
            "amount": 500,
            "campaign_slug": "education",
            "pan_number": "ABCDE1234F",
        }
        self.order_counter = 0
        patcher = mock.patch("apps.donations.views.create_order", side_effect=self._fake_order)
        self.create_order = patcher.start()
        self.addCleanup(patcher.stop)

    def _fake_order(self, amount_paise, receipt="", notes=None):
        self.order_counter += 1
        return {"id": f"order_{self.order_counter}", "amount": amount_paise}

    def _create(self, body=None, key=None):
        headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        return self.client.post(
            reverse("donations:create-order"), body or self.order_body, format="json", **headers
        )

    def _webhook(self, event_id, event, entity_payload):
        body = json.dumps({"id": event_id, "event": event, "payload": entity_payload}).encode()
        return self.client.generic(
            "POST", reverse("webhooks:razorpay-webhook"), body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest(),
        )

    def _captured(self, event_id, order_id, amount=50000, payment_id="pay_1", method="upi"):
        return self._webhook(event_id, "payment.captured", {
            "payment": {"entity": {
                "id": payment_id, "order_id": order_id, "amount": amount, "currency": "INR", "method": method,
            }},
        })

    # ── create-order ────────────────────────────────────────────────────

    def _post_invalid(self, **overrides):
        body = {**self.order_body, **overrides}
        return self.client.post(reverse("donations:create-order"), body, format="json")

    def test_validation_errors_are_donor_friendly(self):
        response = self._post_invalid(amount=0)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.data["success"])
        self.assertNotIn("Ensure this value", response.data["message"])
        self.assertNotIn("amount:", response.data["message"])
        self.assertIn("amount of at least", response.data["message"])

        response = self._post_invalid(email="not-an-email")
        self.assertEqual(response.data["message"], "Please enter a valid email address.")

        response = self._post_invalid(full_name="")
        self.assertEqual(response.data["message"], "Please enter your name.")

    def test_create_order_stores_donor_snapshot(self):
        response = self._create()
        self.assertEqual(response.status_code, 201)
        donation = Donation.objects.get()
        self.assertEqual(donation.amount_paise, 50000)
        self.assertEqual(donation.notes["donor"]["pan_number"], "ABCDE1234F")

    def test_razorpay_order_carries_donation_id(self):
        response = self._create()
        donation = Donation.objects.get()
        self.assertEqual(response.data["donation_id"], str(donation.id))
        kwargs = self.create_order.call_args.kwargs
        self.assertEqual(kwargs["receipt"], f"boh_{donation.id.hex[:20]}")
        self.assertLessEqual(len(kwargs["receipt"]), 40)
        self.assertEqual(kwargs["notes"], {"donation_id": str(donation.id), "campaign": "education"})

    def test_same_idempotency_key_returns_same_order(self):
        first = self._create(key="form-submit-123")
        second = self._create(key="form-submit-123")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(first.data["razorpay_order_id"], second.data["razorpay_order_id"])
        self.assertEqual(second["Idempotent-Replayed"], "true")
        self.assertEqual(self.create_order.call_count, 1)
        self.assertEqual(Donation.objects.count(), 1)

    def test_idempotency_key_reused_with_different_body_is_rejected(self):
        self._create(key="form-submit-123")
        response = self._create({**self.order_body, "amount": 900}, key="form-submit-123")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(Donation.objects.count(), 1)

    def test_gateway_failure_does_not_burn_idempotency_key(self):
        self.create_order.side_effect = [Exception("gateway down"), {"id": "order_ok", "amount": 50000}]
        self.assertEqual(self._create(key="retry-key-1").status_code, 502)
        response = self._create(key="retry-key-1")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["razorpay_order_id"], "order_ok")

    def test_existing_donor_is_not_overwritten_by_public_checkout(self):
        Donor.objects.create(full_name="Real Owner", email="asha@example.com", pan_number="ZZZZZ9999Z")
        self._create({**self.order_body, "full_name": "Attacker", "pan_number": "ABCDE1234F"})
        donor = Donor.objects.get(email="asha@example.com")
        self.assertEqual(donor.full_name, "Real Owner")
        self.assertEqual(donor.pan_number, "ZZZZZ9999Z")

    # ── verify ──────────────────────────────────────────────────────────

    def test_verify_marks_paid_and_is_repeatable(self):
        order_id = self._create().data["razorpay_order_id"]
        body = {
            "razorpay_order_id": order_id,
            "razorpay_payment_id": "pay_1",
            "razorpay_signature": sign(f"{order_id}|pay_1"),
        }
        url = reverse("donations:verify-payment")
        self.assertEqual(self.client.post(url, body, format="json").status_code, 200)
        self.assertEqual(self.client.post(url, body, format="json").status_code, 200)
        self.assertEqual(Donation.objects.get().status, Donation.Status.PAID)

    def test_verify_emails_html_receipt_once_even_with_webhook(self):
        from django.core import mail

        order_id = self._create().data["razorpay_order_id"]
        body = {
            "razorpay_order_id": order_id,
            "razorpay_payment_id": "pay_1",
            "razorpay_signature": sign(f"{order_id}|pay_1"),
        }
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("donations:verify-payment"), body, format="json")
        with self.captureOnCommitCallbacks(execute=True):
            self._captured("evt_fast", order_id)

        receipt = Receipt.objects.get()
        self.assertEqual(receipt.status, Receipt.Status.SENT)
        receipt_emails = [m for m in mail.outbox if receipt.receipt_number in m.subject]
        self.assertEqual(len(receipt_emails), 1)
        email = receipt_emails[0]
        self.assertEqual(email.to, ["asha@example.com"])
        self.assertEqual(email.attachments, [])
        html = email.alternatives[0][0]
        self.assertIn(receipt.receipt_number, html)
        self.assertIn("Five Hundred Rupees Only", html)
        self.assertNotIn("ABCDE1234F", html)        # donor PAN
        self.assertNotIn("asha@example.com", html)  # donor contact details

    def test_webhook_after_verify_records_method_and_counts_once(self):
        order_id = self._create().data["razorpay_order_id"]
        body = {
            "razorpay_order_id": order_id,
            "razorpay_payment_id": "pay_1",
            "razorpay_signature": sign(f"{order_id}|pay_1"),
        }
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("donations:verify-payment"), body, format="json")
        self.assertEqual(Donation.objects.get().payment_method, "")

        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self._captured("evt_after_verify", order_id, method="card").status_code, 200)

        donation = Donation.objects.get()
        self.assertEqual(donation.status, Donation.Status.PAID)
        self.assertEqual(donation.payment_method, "card")
        self.assertEqual(donation.razorpay_payment_id, "pay_1")
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.raised_paise, 50000)
        self.assertEqual(self.campaign.donor_count, 1)
        self.assertEqual(Receipt.objects.count(), 1)

    def test_verify_rejects_bad_signature(self):
        order_id = self._create().data["razorpay_order_id"]
        response = self.client.post(reverse("donations:verify-payment"), {
            "razorpay_order_id": order_id, "razorpay_payment_id": "pay_1", "razorpay_signature": "bad",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("signature", response.data["message"].lower())
        self.assertEqual(Donation.objects.get().status, Donation.Status.CREATED)

    def test_order_creation_retries_once_after_a_network_blip(self):
        """A single dropped connection to Razorpay must not fail the donor's click."""
        import requests
        from apps.donations import razorpay_client

        ok = mock.Mock(ok=True, status_code=200)
        ok.json.return_value = {"id": "order_retry", "amount": 1000, "currency": "INR"}
        with mock.patch.object(razorpay_client.requests, "post",
                               side_effect=[requests.ConnectionError("reset"), ok]) as post:
            order = razorpay_client.create_order(amount_paise=1000, receipt="r1")
        self.assertEqual(order["id"], "order_retry")
        self.assertEqual(post.call_count, 2)

        with mock.patch.object(razorpay_client.requests, "post",
                               side_effect=requests.Timeout("slow")) as post:
            with self.assertRaises(requests.Timeout):
                razorpay_client.create_order(amount_paise=1000, receipt="r2")
        self.assertEqual(post.call_count, 2)

    # ── webhook ─────────────────────────────────────────────────────────

    def test_blank_secrets_reject_everything(self):
        """An HMAC keyed with an empty secret is forgeable, so a blank secret must fail closed."""
        order_id = self._create().data["razorpay_order_id"]
        with self.settings(RAZORPAY_KEY_SECRET="", RAZORPAY_WEBHOOK_SECRET=""):
            verify = self.client.post(reverse("donations:verify-payment"), {
                "razorpay_order_id": order_id,
                "razorpay_payment_id": "pay_1",
                "razorpay_signature": sign(f"{order_id}|pay_1", secret=""),
            }, format="json")
            self.assertEqual(verify.status_code, 400)

            body = json.dumps({"id": "evt_forged", "event": "payment.captured", "payload": {
                "payment": {"entity": {"id": "pay_1", "order_id": order_id, "amount": 50000, "currency": "INR"}},
            }}).encode()
            webhook = self.client.generic(
                "POST", reverse("webhooks:razorpay-webhook"), body, content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE=hmac.new(b"", body, hashlib.sha256).hexdigest(),
            )
            self.assertEqual(webhook.status_code, 400)
        self.assertEqual(Donation.objects.get().status, Donation.Status.CREATED)
        self.assertFalse(PaymentEvent.objects.exists())

    def test_webhook_rejects_bad_signature(self):
        response = self.client.post(
            reverse("webhooks:razorpay-webhook"), {"id": "evt", "event": "payment.captured"},
            format="json", HTTP_X_RAZORPAY_SIGNATURE="bad",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(PaymentEvent.objects.exists())

    def test_payment_captured_counts_once_and_issues_one_receipt(self):
        order_id = self._create().data["razorpay_order_id"]
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self._captured("evt_1", order_id).status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            replay = self._captured("evt_1", order_id)
        self.assertEqual(replay.data["status"], "already_processed")

        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.raised_paise, 50000)
        self.assertEqual(self.campaign.donor_count, 1)
        receipt = Receipt.objects.get()
        self.assertTrue(receipt.receipt_number.startswith("BOH/"))
        self.assertEqual(receipt.status, Receipt.Status.SENT)

    def test_failed_event_is_retried_not_dropped(self):
        order_id = self._create().data["razorpay_order_id"]
        with mock.patch(
            "apps.webhooks.views.add_to_campaign_total", side_effect=RuntimeError("db hiccup")
        ):
            self.assertEqual(self._captured("evt_2", order_id).status_code, 500)

        # Whole event rolled back; Razorpay's retry processes it
        self.assertEqual(Donation.objects.get().status, Donation.Status.CREATED)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self._captured("evt_2", order_id).data["status"], "ok")
        self.assertEqual(Donation.objects.get().status, Donation.Status.PAID)

    def test_amount_mismatch_is_not_marked_paid(self):
        order_id = self._create().data["razorpay_order_id"]
        self._captured("evt_3", order_id, amount=100)
        donation = Donation.objects.get()
        self.assertEqual(donation.status, Donation.Status.CREATED)
        self.assertEqual(donation.notes["amount_mismatch"], 100)

    def test_refund_processed_applies_once(self):
        order_id = self._create().data["razorpay_order_id"]
        with self.captureOnCommitCallbacks(execute=True):
            self._captured("evt_4", order_id)
        refund = {"refund": {"entity": {"id": "rfnd_1", "payment_id": "pay_1", "amount": 20000}}}
        self._webhook("evt_5", "refund.created", refund)  # not applied until processed
        self.assertEqual(Donation.objects.get().refunded_paise, 0)
        self._webhook("evt_6", "refund.processed", refund)
        self._webhook("evt_7", "refund.processed", refund)  # a replay changes nothing

        donation = Donation.objects.get()
        self.assertEqual(donation.refunded_paise, 20000)
        self.assertEqual(donation.status, Donation.Status.PARTIALLY_REFUNDED)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.raised_paise, 30000)

    def test_monthly_giving_is_not_offered(self):
        response = self._create({**self.order_body, "frequency": "monthly"})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn("razorpay_order_id", response.data)
        self.assertNotIn("razorpay_subscription_id", response.data)
        self.assertEqual(Donation.objects.get().frequency, Donation.Frequency.ONE_TIME)
        self.assertEqual(Subscription.objects.count(), 0)
        self.assertEqual(self.client.post("/api/v1/donations/verify-subscription/", {}, format="json").status_code, 404)

    # ── status + receipt download ───────────────────────────────────────

    def test_status_endpoint_and_token_download(self):
        response = self._create()
        donation_id, order_id = response.data["donation_id"], response.data["razorpay_order_id"]
        status_url = reverse("donations:donation-status", args=[donation_id])

        pending = self.client.get(status_url).data
        self.assertEqual(pending["receipt"]["status"], "pending")
        self.assertNotIn("email", json.dumps(pending))

        with self.captureOnCommitCallbacks(execute=True):
            self._captured("evt_9", order_id)
        ready = self.client.get(status_url).data
        self.assertEqual(ready["status"], "paid")
        self.assertIsNotNone(ready["receipt"]["download_url"])

        token = Receipt.objects.get().access_token
        self.assertEqual(self.client.get(reverse("receipts:receipt-download", args=[token])).status_code, 200)
        self.assertEqual(self.client.get(reverse("receipts:receipt-download", args=["guess"])).status_code, 404)
