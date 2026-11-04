"""Tests for the admin dashboard API: role capabilities, refunds, exports, CRUD."""

from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.campaigns.models import Campaign
from apps.donations.models import Donation
from apps.donors.models import Donor

User = get_user_model()


class AdminApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.admin = User.objects.create_user("admin", "a@example.com", "x", is_staff=True)
        self.superadmin = User.objects.create_superuser("root", "r@example.com", "x")
        self.campaign = Campaign.objects.create(slug="edu", name="Edu", description="x", goal_paise=100000)
        self.donor = Donor.objects.create(full_name="=HYPERLINK(\"evil\")", email="d@example.com")
        self.donation = Donation.objects.create(
            donor=self.donor, campaign=self.campaign, amount_paise=50000,
            status=Donation.Status.PAID, razorpay_order_id="order_1", razorpay_payment_id="pay_1",
            campaign_total_updated=True,
        )

    def test_anonymous_and_plain_users_are_denied(self):
        url = reverse("admin_api:dashboard")
        self.assertEqual(self.client.get(url).status_code, 401)
        self.client.force_authenticate(User.objects.create_user("plain", "p@example.com", "x"))
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_staff_get_totals_but_no_donor_data(self):
        self.client.force_authenticate(self.admin)
        response = self.client.get(reverse("admin_api:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["kpis"]["donations_inr"]["value"], 500)
        self.assertEqual(response.data["recent_donations"], [])
        self.assertNotIn(self.donor.email, response.content.decode())

        self.client.force_authenticate(self.superadmin)
        recent = self.client.get(reverse("admin_api:dashboard")).data["recent_donations"]
        self.assertEqual(len(recent), 1)

    def test_staff_are_refused_donor_finance_and_governance_endpoints(self):
        donation, donor = [self.donation.pk], [self.donor.pk]
        refused = [
            ("get", "donation-list", []), ("get", "donation-detail", donation),
            ("get", "donation-export", []), ("post", "donation-refund", donation),
            ("get", "donor-list", []), ("get", "donor-detail", donor), ("get", "donor-export", []),
            ("get", "receipt-list", []), ("get", "receipt-detail", [1]), ("get", "receipt-download", [1]),
            ("post", "receipt-resend", [1]), ("post", "receipt-regenerate", [1]),
            ("get", "subscription-list", []), ("post", "subscription-cancel", [self.donation.pk]),
            ("post", "campaign-list", []), ("patch", "campaign-detail", [self.campaign.pk]),
            ("delete", "campaign-detail", [self.campaign.pk]),
            ("get", "user-list", []), ("patch", "user-deactivate", [self.superadmin.pk]),
        ]
        self.client.force_authenticate(self.admin)
        for method, name, args in refused:
            with self.subTest(endpoint=name, method=method):
                response = getattr(self.client, method)(reverse(f"admin_api:{name}", args=args), {}, format="json")
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.data["message"], "SuperAdmin access required.")
        self.donation.refresh_from_db()
        self.assertEqual(self.donation.status, Donation.Status.PAID)

    def test_staff_manage_content_enquiries_and_read_campaign_totals(self):
        self.client.force_authenticate(self.admin)
        for name in ["content-program-list", "content-gallery-list", "content-hero-list", "content-about-list",
                     "content-team-list", "content-impact-stat-list", "inquiry-list", "campaign-list"]:
            with self.subTest(endpoint=name):
                self.assertEqual(self.client.get(reverse(f"admin_api:{name}")).status_code, 200)
        created = self.client.post(reverse("admin_api:content-faq-list"), {"question": "Q?", "answer": "A."}, format="json")
        self.assertEqual(created.status_code, 201, created.data)

    def test_superadmin_reaches_every_area(self):
        self.client.force_authenticate(self.superadmin)
        for name in ["dashboard", "donation-list", "donor-list", "receipt-list", "subscription-list",
                     "user-list", "campaign-list", "content-program-list", "inquiry-list"]:
            with self.subTest(endpoint=name):
                self.assertEqual(self.client.get(reverse(f"admin_api:{name}")).status_code, 200)
        users = self.client.get(reverse("admin_api:user-list")).data["results"]
        self.assertEqual({u["username"]: u["role"] for u in users}, {"admin": "admin", "root": "superadmin"})

    def test_capability_names_are_checked(self):
        from apps.accounts.permissions import CAPABILITIES, HasCapability

        with self.assertRaises(ValueError):
            HasCapability("donations.veiw")
        self.assertLess(CAPABILITIES["admin"], CAPABILITIES["superadmin"])

    def test_export_neutralises_formula_injection(self):
        self.client.force_authenticate(self.superadmin)
        body = self.client.get(reverse("admin_api:donor-export")).content.decode()
        self.assertIn("'=HYPERLINK", body)

    def test_refund_cannot_exceed_remaining_amount(self):
        self.client.force_authenticate(self.superadmin)
        url = reverse("admin_api:donation-refund", args=[self.donation.pk])
        self.assertEqual(self.client.post(url, {"amount_inr": "600"}, format="json").status_code, 400)

        with mock.patch(
            "apps.admin_api.views.create_refund", return_value={"id": "rfnd_1", "amount": 50000}
        ) as refund:
            response = self.client.post(url, {}, format="json")
        self.assertEqual(response.status_code, 200)
        refund.assert_called_once_with("pay_1", 50000, "")
        self.donation.refresh_from_db()
        self.assertEqual(self.donation.status, Donation.Status.REFUNDED)

    def test_login_only_issues_tokens_to_dashboard_users(self):
        User.objects.create_user("plain", "p@example.com", "pass-12345-word")
        self.admin.set_password("pass-12345-word")
        self.admin.save()
        url = reverse("accounts:token_obtain_pair")
        self.assertEqual(
            self.client.post(url, {"username": "plain", "password": "pass-12345-word"}).status_code, 401
        )
        ok = self.client.post(url, {"username": "admin", "password": "pass-12345-word"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data["user"]["role"], "admin")

    def test_campaign_crud_with_presets(self):
        self.client.force_authenticate(self.superadmin)
        response = self.client.post(reverse("admin_api:campaign-list"), {
            "slug": "elder-care", "name": "Elder care", "description": "x", "goal_inr": 5000,
            "preset_amounts": [{"amount_inr": 500, "label": "A meal"}],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        campaign = Campaign.objects.get(slug="elder-care")
        self.assertEqual(campaign.goal_paise, 500000)
        self.assertEqual(campaign.preset_amounts.get().amount_paise, 50000)

        # Campaigns with donations cannot be deleted
        delete = self.client.delete(reverse("admin_api:campaign-detail", args=[self.campaign.pk]))
        self.assertEqual(delete.status_code, 400)

    def test_dashboard_kpis_count_this_month(self):
        from django.utils import timezone

        self.donation.paid_at = timezone.now()
        self.donation.refunded_paise = 10000
        self.donation.save()
        self.client.force_authenticate(self.superadmin)
        kpis = self.client.get(reverse("admin_api:dashboard")).data["kpis"]
        self.assertEqual(kpis["donations_inr"], {"value": 400, "this_month": 400, "last_month": 0})
        self.assertEqual(kpis["donors"]["this_month"], 1)
        self.assertEqual(kpis["successful_transactions"]["value"], 1)

    def test_trend_has_a_row_for_every_month(self):
        self.client.force_authenticate(self.admin)
        url = reverse("admin_api:dashboard-trend")
        rows = self.client.get(url, {"from_date": "2026-01-15", "to_date": "2026-04-02"}).data
        self.assertEqual([r["month"] for r in rows], ["2026-01", "2026-02", "2026-03", "2026-04"])
        self.assertEqual(rows[0], {"month": "2026-01", "label": "Jan 2026", "total_inr": 0, "count": 0})
        self.assertEqual(self.client.get(url, {"from_date": "2026-05-01", "to_date": "2026-01-01"}).status_code, 400)

    def test_anonymous_donors_are_masked_and_not_searchable(self):
        self.donation.is_anonymous = True
        self.donation.save()
        self.donor.full_name = "Meera Iyer"
        self.donor.pan_number = "ABCDE1234F"
        self.donor.save()
        self.client.force_authenticate(self.superadmin)
        row = self.client.get(reverse("admin_api:donation-list")).data["results"][0]
        self.assertEqual((row["donor_name"], row["donor_email"]), ("Anonymous donor", ""))
        self.assertEqual(self.client.get(reverse("admin_api:donation-list"), {"search": "Meera"}).data["count"], 0)
        by_id = self.client.get(reverse("admin_api:donation-list"), {"search": str(self.donation.pk)[:8]})
        self.assertEqual(by_id.data["count"], 1)

        detail = self.client.get(reverse("admin_api:donation-detail", args=[self.donation.pk])).data
        self.assertEqual(detail["donor"]["full_name"], "Meera Iyer")
        self.assertEqual(detail["donor"]["pan_masked"], "ABC••••34F")
        self.assertNotIn("ABCDE1234F", str(detail))
        self.assertEqual(detail["transaction"]["status"], "success")

    def test_enquiries_can_be_deleted_and_use_new_statuses(self):
        from apps.inquiries.models import Inquiry

        inquiry = Inquiry.objects.create(full_name="A", email="a@x.com", subject="S", message="M")
        self.client.force_authenticate(self.admin)
        url = reverse("admin_api:inquiry-detail", args=[inquiry.pk])
        self.assertEqual(self.client.patch(url, {"status": "resolved"}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(url, {"status": "closed"}, format="json").status_code, 400)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_gallery_accepts_blank_program(self):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (1, 1)).save(buf, "PNG")
        gif = SimpleUploadedFile("p.png", buf.getvalue(), content_type="image/png")
        self.client.force_authenticate(self.admin)
        response = self.client.post(reverse("admin_api:content-gallery-list"),
                                    {"image": gif, "program": "", "title": "General"}, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(response.data["program"])

    def test_login_with_email(self):
        self.admin.set_password("pass-12345-word")
        self.admin.save()
        url = reverse("accounts:token_obtain_pair")
        ok = self.client.post(url, {"email": "A@example.com", "password": "pass-12345-word"})
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertIn("password_changed_at", ok.data["user"])
        self.assertEqual(self.client.post(url, {"email": "nobody@example.com", "password": "x"}).status_code, 401)

    def test_superadmin_cannot_deactivate_self(self):
        self.client.force_authenticate(self.superadmin)
        url = reverse("admin_api:user-deactivate", args=[self.superadmin.pk])
        self.assertEqual(self.client.patch(url).status_code, 400)
        url = reverse("admin_api:user-deactivate", args=[self.admin.pk])
        self.assertEqual(self.client.patch(url).status_code, 200)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_active)
