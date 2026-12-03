"""The donor's updates choice is stored exactly as they made it."""

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.campaigns.models import Campaign
from apps.donations.models import Donation
from apps.donors.models import Donor


@override_settings(
    BANK_TRANSFER_ENABLED=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SEND_EMAIL_VIA_RESEND=False,
    CELERY_TASK_ALWAYS_EAGER=True,
)
class UpdatesConsentTests(TestCase):
    def setUp(self):
        cache.clear()
        Campaign.objects.create(slug="education", name="Education", description="x", goal_paise=10_000_000)

    def _donate(self, **extra):
        body = {"full_name": "Asha Kumar", "email": "asha@example.com", "amount": 2000,
                "campaign_slug": "education", **extra}
        response = APIClient().post(reverse("donations:bank-transfer"), body, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return Donation.objects.order_by("-created_at").first()

    def test_no_consent_when_box_is_unticked_or_missing(self):
        for extra in ({}, {"wants_updates": False}):
            with self.subTest(extra=extra):
                Donation.objects.all().delete()
                Donor.objects.all().delete()
                donation = self._donate(**extra)
                self.assertFalse(donation.donor.wants_updates)
                self.assertIsNone(donation.donor.consent_given_at)
                self.assertIs(donation.notes["wants_updates"], False)

    def test_consent_and_time_saved_when_ticked(self):
        donation = self._donate(wants_updates=True)
        self.assertTrue(donation.donor.wants_updates)
        self.assertIsNotNone(donation.donor.consent_given_at)
        self.assertIs(donation.notes["wants_updates"], True)

    def test_existing_donor_is_not_changed_but_choice_is_kept_on_the_donation(self):
        self._donate()
        donation = self._donate(wants_updates=True)
        self.assertFalse(donation.donor.wants_updates)
        self.assertIs(donation.notes["wants_updates"], True)
