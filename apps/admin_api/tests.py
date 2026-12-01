"""Tests for the admin dashboard API: role capabilities, exports, CRUD."""

from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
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
            ("get", "donation-export", []),
            ("get", "donor-list", []), ("get", "donor-detail", donor), ("get", "donor-export", []),
            ("get", "receipt-list", []), ("get", "receipt-detail", [1]), ("get", "receipt-download", [1]),
            ("post", "receipt-resend", [1]), ("post", "receipt-regenerate", [1]),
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
        for name in ["dashboard", "donation-list", "donor-list", "receipt-list",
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

    def test_admin_api_cannot_start_refunds(self):
        """Refunds are made in the Razorpay dashboard; the API has no refund endpoint."""
        self.client.force_authenticate(self.superadmin)
        response = self.client.post(f"/api/v1/admin/donations/{self.donation.pk}/refund/", {}, format="json")
        self.assertEqual(response.status_code, 404)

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

    def test_dashboard_overview_counts(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.content.models import ImpactStat

        ImpactStat.objects.create(label="Children Educated", value="500+", icon="FiSmile")
        User.objects.create_user("gone", "g@example.com", "x", is_staff=True, is_active=False)
        old_donor = Donor.objects.create(full_name="Old", email="o@example.com")
        Donation.objects.create(donor=old_donor, campaign=self.campaign, amount_paise=1000, status=Donation.Status.PAID,
                                razorpay_order_id="order_old", paid_at=timezone.now() - timedelta(days=400))
        self.donation.paid_at = timezone.now()
        self.donation.save()
        self.client.force_authenticate(self.superadmin)
        overview = self.client.get(reverse("admin_api:dashboard-stats")).data
        self.assertEqual(overview["total_children"], {"value": "500+", "label": "Children Educated"})
        self.assertEqual(overview["staff_members"], 1)  # active Staff only; Super Admins and inactive excluded
        self.assertEqual(overview["active_donors"], 1)  # the 400-day-old donor doesn't count

    def test_dashboard_alerts_and_activity(self):
        from django.utils import timezone

        self.donation.paid_at = timezone.now()
        self.donation.save()
        Donation.objects.create(donor=self.donor, campaign=self.campaign, amount_paise=20000,
                                status=Donation.Status.FAILED, razorpay_order_id="order_f", failure_reason="Card declined")
        self.client.force_authenticate(self.superadmin)
        data = self.client.get(reverse("admin_api:dashboard")).data
        self.assertEqual([a["kind"] for a in data["alerts"]], ["payment_failed"])
        self.assertEqual(data["alerts"][0]["title"], "1 payment failed this week")
        kinds = [a["kind"] for a in data["activity"]]
        self.assertIn("donation", kinds)
        self.assertIn("payment_failed", kinds)
        self.assertEqual(next(a for a in data["activity"] if a["kind"] == "donation")["title"].split(" donated ")[1], "₹500")

        self.client.force_authenticate(self.admin)  # Staff: no donor names, no payment alerts
        data = self.client.get(reverse("admin_api:dashboard")).data
        self.assertEqual(data["alerts"], [])
        self.assertNotIn("donation", [a["kind"] for a in data["activity"]])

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

    def test_overview_stats(self):
        from django.utils import timezone

        from apps.content.models import ImpactStat

        ImpactStat.objects.create(value="400+", label="Children in school", is_active=True)
        Donation.objects.filter(pk=self.donation.pk).update(paid_at=timezone.now(), refunded_paise=10000,
                                                            status=Donation.Status.PARTIALLY_REFUNDED)
        Donation.objects.create(donor=self.donor, campaign=self.campaign, amount_paise=99900,
                                status=Donation.Status.FAILED, razorpay_order_id="order_f")

        self.client.force_authenticate(self.superadmin)
        data = self.client.get(reverse("admin_api:dashboard-stats")).data
        self.assertEqual(data["total_children"], {"value": "400+", "label": "Children in school"})
        self.assertEqual(data["staff_members"], 1)
        self.assertEqual(data["active_donors"], 1)
        self.assertEqual(data["donations_inr"], {"value": 400, "this_month": 400, "last_month": 0})
        self.assertEqual(data["successful_donations"]["value"], 1)
        self.assertNotIn(self.donor.email, str(data))

    def test_cause_allocation(self):
        from datetime import timedelta

        from django.utils import timezone

        other = Campaign.objects.create(slug="elderly", name="Elderly", description="x", goal_paise=1)
        Campaign.objects.create(slug="old", name="Old", description="x", goal_paise=1,
                                status=Campaign.Status.ARCHIVED)
        now = timezone.now()
        Donation.objects.filter(pk=self.donation.pk).update(paid_at=now)
        Donation.objects.create(donor=self.donor, campaign=other, amount_paise=150000, refunded_paise=50000,
                                status=Donation.Status.PARTIALLY_REFUNDED, paid_at=now, razorpay_order_id="o2")
        # Outside the range and failed payments don't count
        Donation.objects.create(donor=self.donor, campaign=self.campaign, amount_paise=70000,
                                status=Donation.Status.PAID, paid_at=now - timedelta(days=800), razorpay_order_id="o3")
        Donation.objects.create(donor=self.donor, campaign=other, amount_paise=70000,
                                status=Donation.Status.FAILED, razorpay_order_id="o4")

        self.client.force_authenticate(self.admin)  # totals only, so Staff may read it too
        url = reverse("admin_api:dashboard-causes")
        data = self.client.get(url).data
        self.assertEqual(data["total_inr"], 1500)
        self.assertEqual(
            [(c["slug"], c["net_inr"], c["gross_inr"], c["donations"], c["share"]) for c in data["causes"]],
            [("elderly", 1000, 1500, 1, 66.7), ("edu", 500, 500, 1, 33.3)],
        )

        today = timezone.localdate().isoformat()
        self.assertEqual(self.client.get(url, {"from_date": today, "to_date": "2000-01-01"}).status_code, 400)
        self.assertEqual(self.client.get(url, {"from_date": "nope"}).status_code, 400)
        empty = self.client.get(url, {"from_date": "2000-01-01", "to_date": "2000-12-31"}).data
        self.assertEqual(empty["total_inr"], 0)
        self.assertEqual({c["share"] for c in empty["causes"]}, {0})

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", SEND_EMAIL_VIA_RESEND=False,
                       ADMIN_URL="https://admin.example.org")
    def test_adding_a_user_emails_sign_in_steps(self):
        from django.core import mail

        self.superadmin.first_name, self.superadmin.last_name = "Ravi", "Kumar"
        self.superadmin.save()
        self.client.force_authenticate(self.superadmin)
        url = reverse("admin_api:user-list")
        response = self.client.post(url, {"username": "priya", "email": "priya@example.com", "first_name": "Priya",
                                          "last_name": "S", "role": "admin"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["welcome_email_sent"])
        self.assertIn("welcome email", response.data["message"])
        self.assertEqual(response.data["role"], "admin")
        user = User.objects.get(username="priya")
        self.assertFalse(user.has_usable_password())
        self.assertTrue(user.is_staff and not user.is_superuser)

        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, ["priya@example.com"])
        self.assertIn("admin dashboard", email.subject)
        html = email.alternatives[0][0]
        for body in (email.body, html):
            self.assertIn("https://admin.example.org/login", body)
            self.assertIn("Ravi Kumar", body)
            self.assertIn("Staff", body)
            self.assertIn("priya@example.com", body)

        # Same email in another case is refused, and nothing is sent
        dup = self.client.post(url, {"username": "priya2", "email": "PRIYA@example.com", "first_name": "P",
                                     "role": "admin"}, format="json")
        self.assertEqual(dup.status_code, 400)
        self.assertIn("email", dup.data["errors"])
        self.assertEqual(str(dup.data["errors"]["email"][0]), "Someone already uses this email.")
        self.assertEqual(len(mail.outbox), 1)

        # A deactivated account still holds its email; the error names it so it can be reactivated
        User.objects.filter(username="priya").update(is_active=False)
        dup = self.client.post(url, {"username": "priya3", "email": "priya@example.com", "first_name": "P",
                                     "role": "admin"}, format="json")
        self.assertEqual(dup.status_code, 400)
        self.assertIn("@priya", str(dup.data["errors"]["email"][0]))
        self.assertIn("Reactivate", str(dup.data["errors"]["email"][0]))
        self.assertEqual(len(mail.outbox), 1)

        # Staff can't add users, and nothing is sent
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post(url, {"username": "x", "email": "x@example.com", "first_name": "X",
                                                "role": "admin"}, format="json").status_code, 403)
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(SEND_EMAIL_VIA_RESEND=True, RESEND_API_KEY="re_test_key", DEFAULT_FROM_EMAIL="team@example.com")
    def test_welcome_email_goes_through_resend(self):
        import resend

        self.client.force_authenticate(self.superadmin)
        url = reverse("admin_api:user-list")
        body = {"username": "meera", "email": "meera@example.com", "first_name": "Meera", "role": "superadmin"}
        with mock.patch("apps.accounts.mailer.resend.Emails.send", return_value={"id": "email_1"}) as send:
            response = self.client.post(url, body, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["welcome_email_sent"])
        params = send.call_args.args[0]
        self.assertEqual(params["to"], ["meera@example.com"])
        self.assertEqual(params["from"], "team@example.com")
        self.assertIn("Super Admin", params["html"])
        self.assertIn({"name": "category", "value": "dashboard_welcome"}, params["tags"])

        # Resend refusing the email doesn't stop the user being added
        body = {"username": "arun", "email": "arun@example.com", "first_name": "Arun", "role": "admin"}
        with mock.patch("apps.accounts.mailer.resend.Emails.send", side_effect=resend.exceptions.ResendError(
                code=403, error_type="validation_error", message="Domain not verified", suggested_action="")):
            response = self.client.post(url, body, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.data["welcome_email_sent"])
        self.assertIn("couldn't be sent", response.data["message"])
        self.assertTrue(User.objects.filter(username="arun").exists())

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", SEND_EMAIL_VIA_RESEND=False)
    def test_resend_welcome_email(self):
        from django.core import mail

        url = reverse("admin_api:user-resend-welcome", args=[self.admin.pk])
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post(url).status_code, 403)  # Staff can't
        self.assertEqual(len(mail.outbox), 0)

        self.client.force_authenticate(self.superadmin)
        response = self.client.post(url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(mail.outbox[0].to, ["a@example.com"])

        with mock.patch("apps.admin_api.views.send_welcome_email", return_value=False):
            self.assertEqual(self.client.post(url).status_code, 503)

        self.admin.is_active = False
        self.admin.save()
        self.assertEqual(self.client.post(url).status_code, 400)
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", SEND_EMAIL_VIA_RESEND=False,
                       ADMIN_URL="https://admin.example.org")
    def test_deactivate_and_activate_email_the_user(self):
        from django.core import mail

        self.superadmin.first_name, self.superadmin.last_name = "Ravi", "Kumar"
        self.superadmin.save()
        self.client.force_authenticate(self.superadmin)
        off = reverse("admin_api:user-deactivate", args=[self.admin.pk])
        on = reverse("admin_api:user-activate", args=[self.admin.pk])

        response = self.client.post(off, {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["email_sent"])
        self.assertIn("emailed", response.data["message"])
        email = mail.outbox[-1]
        self.assertEqual(email.to, ["a@example.com"])
        self.assertIn("turned off", email.subject)
        for body in (email.body, email.alternatives[0][0]):
            self.assertIn("Ravi Kumar", body)
            self.assertIn("r@example.com", body)

        # Deactivating again changes nothing, so no second email
        self.assertIsNone(self.client.post(off, {}, format="json").data["email_sent"])
        self.assertEqual(len(mail.outbox), 1)

        response = self.client.post(on, {}, format="json")
        self.assertTrue(response.data["email_sent"])
        self.assertIn("back on", mail.outbox[-1].subject)
        self.assertIn("https://admin.example.org/login", mail.outbox[-1].body)

        # notify=false: the change happens quietly
        response = self.client.post(off, {"notify": False}, format="json")
        self.assertIsNone(response.data["email_sent"])
        self.assertEqual(len(mail.outbox), 2)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_active)

        # A failed email doesn't undo the change
        with mock.patch("apps.admin_api.views.send_access_changed_email", return_value=False):
            response = self.client.post(on, {}, format="json")
        self.assertFalse(response.data["email_sent"])
        self.assertIn("couldn't be sent", response.data["message"])
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_user_role_filter_and_post_deactivate(self):
        self.client.force_authenticate(self.superadmin)
        url = reverse("admin_api:user-list")
        self.assertEqual([u["username"] for u in self.client.get(url, {"role": "admin"}).data["results"]], ["admin"])
        self.assertEqual([u["username"] for u in self.client.get(url, {"role": "superadmin"}).data["results"]], ["root"])
        self.assertEqual(self.client.post(reverse("admin_api:user-deactivate", args=[self.admin.pk])).status_code, 200)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_active)

    def test_superadmin_cannot_deactivate_self(self):
        self.client.force_authenticate(self.superadmin)
        url = reverse("admin_api:user-deactivate", args=[self.superadmin.pk])
        self.assertEqual(self.client.patch(url).status_code, 400)
        url = reverse("admin_api:user-deactivate", args=[self.admin.pk])
        self.assertEqual(self.client.patch(url).status_code, 200)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_active)
