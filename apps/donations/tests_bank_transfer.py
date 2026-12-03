"""Tests for the temporary manual bank-transfer donation flow."""

from io import StringIO

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.campaigns.models import Campaign
from apps.donations.models import BANK_TRANSFER, Donation
from apps.donors.models import Donor
from apps.receipts.models import Receipt

User = get_user_model()


@override_settings(
    BANK_TRANSFER_ENABLED=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SEND_EMAIL_VIA_RESEND=False,
    CELERY_TASK_ALWAYS_EAGER=True,
)
class BankTransferFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.campaign = Campaign.objects.create(
            slug="education", name="Education", description="x", goal_paise=10_000_000,
        )
        self.body = {
            "full_name": "Asha Kumar",
            "email": "asha@example.com",
            "phone": "9876543210",
            "amount": 2000,
            "campaign_slug": "education",
            "pan_number": "ABCDE1234F",
        }
        self.superadmin = User.objects.create_superuser("root", "r@example.com", "x")

    def _create(self, key=None):
        headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("donations:bank-transfer"), self.body, format="json", **headers)

    def _submit_utr(self, donation_id, utr):
        return self.client.post(
            reverse("donations:bank-reference", args=[donation_id]), {"utr": utr}, format="json"
        )

    def _mark_paid(self, donation_id, body=None):
        self.client.force_authenticate(self.superadmin)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("admin_api:donation-mark-paid", args=[donation_id]), body or {}, format="json"
            )
        self.client.force_authenticate(None)
        return response

    # ── public endpoints ────────────────────────────────────────────────

    def test_create_records_pending_bank_transfer_with_reference_code(self):
        response = self._create()
        self.assertEqual(response.status_code, 201, response.data)
        donation = Donation.objects.get()
        self.assertEqual(donation.status, Donation.Status.CREATED)
        self.assertEqual(donation.payment_method, BANK_TRANSFER)
        self.assertIsNone(donation.razorpay_order_id)
        self.assertEqual(donation.amount_paise, 200000)
        self.assertRegex(donation.reference_code, r"^BOH-[A-Z0-9]{5}$")
        self.assertEqual(response.data["reference_code"], donation.reference_code)
        self.assertEqual(donation.notes["donor"]["pan_number"], "ABCDE1234F")
        # Admin team is told about the new pledge
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(donation.reference_code, mail.outbox[0].subject)

    def test_seeded_blind_campaigns_accept_donations(self):
        call_command("seed_campaigns", stdout=StringIO())
        call_command("seed_campaigns", stdout=StringIO())  # runs on every deploy
        for slug in ("blind-children", "blind-new-dresses", "blind-braille-kits", "blind-white-canes",
                     "blind-eye-check-ups"):
            with self.subTest(slug=slug):
                self.body["campaign_slug"] = slug
                response = self._create()
                self.assertEqual(response.status_code, 201, response.data)
                self.assertTrue(Donation.objects.filter(campaign__slug=slug).exists())

    def test_create_is_idempotent(self):
        first = self._create(key="bank-form-123")
        second = self._create(key="bank-form-123")
        self.assertEqual(first.data["donation_id"], second.data["donation_id"])
        self.assertEqual(Donation.objects.count(), 1)

    def test_endpoints_are_hidden_when_disabled(self):
        with self.settings(BANK_TRANSFER_ENABLED=False):
            response = self.client.post(reverse("donations:bank-transfer"), self.body, format="json")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(Donation.objects.count(), 0)

    def test_donor_submits_utr(self):
        donation_id = self._create().data["donation_id"]
        response = self._submit_utr(donation_id, " 4123 4567-8901 ")
        self.assertEqual(response.status_code, 200, response.data)
        donation = Donation.objects.get()
        self.assertEqual(donation.bank_reference, "412345678901")
        self.assertIsNotNone(donation.bank_reference_submitted_at)

        status_data = self.client.get(reverse("donations:donation-status", args=[donation_id])).data
        self.assertEqual(status_data["payment_method"], BANK_TRANSFER)
        self.assertTrue(status_data["bank_reference_submitted"])

    def test_invalid_utr_is_rejected(self):
        donation_id = self._create().data["donation_id"]
        self.assertEqual(self._submit_utr(donation_id, "abc").status_code, 400)
        self.assertEqual(self._submit_utr(donation_id, "<script>").status_code, 400)

    def test_utr_cannot_be_changed_after_confirmation(self):
        donation_id = self._create().data["donation_id"]
        self._mark_paid(donation_id)
        self.assertEqual(self._submit_utr(donation_id, "412345678901").status_code, 400)

    def test_utr_rejected_for_razorpay_donation(self):
        other = Donation.objects.create(
            donor=Donor.objects.create(full_name="X", email="x@example.com"),
            campaign=self.campaign, amount_paise=1000, razorpay_order_id="order_x",
        )
        self.assertEqual(self._submit_utr(other.id, "412345678901").status_code, 404)

    # ── admin actions ───────────────────────────────────────────────────

    def test_mark_paid_updates_total_once_and_sends_receipt(self):
        donation_id = self._create().data["donation_id"]
        mail.outbox.clear()

        response = self._mark_paid(donation_id, {"bank_reference": "412345678901"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], "paid")

        donation = Donation.objects.get()
        self.assertEqual(donation.status, Donation.Status.PAID)
        self.assertIsNotNone(donation.paid_at)
        self.assertEqual(donation.bank_reference, "412345678901")
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.raised_paise, 200000)
        self.assertEqual(self.campaign.donor_count, 1)

        receipt = Receipt.objects.get(donation=donation)
        self.assertEqual(receipt.status, Receipt.Status.SENT)
        receipt_email = next(m for m in mail.outbox if "asha@example.com" in m.to)
        self.assertIn("412345678901", receipt_email.body)

        # A second click is refused and does not double-count
        self.assertEqual(self._mark_paid(donation_id).status_code, 400)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.raised_paise, 200000)

    def test_mark_paid_refused_for_razorpay_donation(self):
        self._create()
        razorpay = Donation.objects.create(
            donor=Donation.objects.get().donor, campaign=self.campaign,
            amount_paise=1000, razorpay_order_id="order_x",
        )
        self.assertEqual(self._mark_paid(razorpay.id).status_code, 400)
        razorpay.refresh_from_db()
        self.assertEqual(razorpay.status, Donation.Status.CREATED)

    def test_mark_failed(self):
        donation_id = self._create().data["donation_id"]
        self.client.force_authenticate(self.superadmin)
        response = self.client.post(
            reverse("admin_api:donation-mark-failed", args=[donation_id]),
            {"reason": "No transfer received in 7 days"}, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        donation = Donation.objects.get()
        self.assertEqual(donation.status, Donation.Status.FAILED)
        self.assertEqual(donation.failure_reason, "No transfer received in 7 days")

    def test_staff_cannot_mark_paid(self):
        donation_id = self._create().data["donation_id"]
        staff = User.objects.create_user("staff", "s@example.com", "x", is_staff=True)
        self.client.force_authenticate(staff)
        response = self.client.post(reverse("admin_api:donation-mark-paid", args=[donation_id]), {}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_admin_search_finds_reference_code_and_utr(self):
        donation_id = self._create().data["donation_id"]
        self._submit_utr(donation_id, "412345678901")
        code = Donation.objects.get().reference_code
        self.client.force_authenticate(self.superadmin)
        for term in (code, "412345678901"):
            results = self.client.get(reverse("admin_api:donation-list"), {"search": term}).data["results"]
            self.assertEqual([r["id"] for r in results], [donation_id])
