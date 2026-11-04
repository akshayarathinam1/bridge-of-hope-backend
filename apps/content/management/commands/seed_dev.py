"""
Seed a local database with the five programs, their campaigns, starter CMS
content and two dashboard accounts. Safe to run more than once.

    python manage.py seed_dev
"""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.campaigns.models import Campaign, PresetAmount
from apps.content.models import FAQ, AboutSection, HeroSection, ImpactStat, PolicyPage, Program

# The cause slugs shared by the backend, the admin dashboard and the public site.
PROGRAMS = [
    ("education", "Education", "Every child deserves a classroom", "🎓", 25_00_000),
    ("child-orphan-care", "Child & Orphan Care", "A safe home and a caring family", "🏠", 20_00_000),
    ("elderly-care", "Elderly Care", "Dignity and company in later years", "🤝", 15_00_000),
    ("medical-support", "Medical Support", "Treatment no family should go without", "🩺", 18_00_000),
    ("social-services", "Social Services", "Food, shelter and relief where it is needed", "🌱", 10_00_000),
]
PRESETS_INR = [(500, "", False), (1000, "", True), (2500, "", False), (5000, "", False)]

DEV_USERS = [
    # username, email, password, is_superuser
    ("dev_superadmin", "superadmin@example.test", "Hope-dev-super-2026", True),
    ("dev_staff", "staff@example.test", "Hope-dev-staff-2026", False),
]


class Command(BaseCommand):
    help = "Seed programs, campaigns, CMS content and dev dashboard users (DEBUG only)."

    def add_arguments(self, parser):
        parser.add_argument("--no-users", action="store_true", help="Skip creating dev accounts.")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Refusing to seed outside DEBUG.")

        for order, (slug, name, tagline, icon, goal_inr) in enumerate(PROGRAMS):
            program, _ = Program.objects.update_or_create(
                slug=slug,
                defaults={"name": name, "tagline": tagline, "icon": icon, "display_order": order,
                          "description": f"{name} programs run by Bridge of Hope Foundation."},
            )
            campaign, created = Campaign.objects.get_or_create(
                slug=slug,
                defaults={"name": name, "tagline": tagline, "icon": icon, "program": program,
                          "description": f"Support our {name.lower()} work.",
                          "goal_paise": goal_inr * 100, "display_order": order,
                          "is_featured": order < 4},
            )
            if created:
                PresetAmount.objects.bulk_create(
                    PresetAmount(campaign=campaign, amount_paise=amt * 100, label=label, is_default=default)
                    for amt, label, default in PRESETS_INR
                )
        self.stdout.write(f"programs + campaigns: {len(PROGRAMS)}")

        if not HeroSection.objects.exists():
            HeroSection.objects.create(
                title="Building bridges of hope",
                subtitle="Education, care and dignity for those who need it most",
            )
        for order, (value, label) in enumerate([("500+", "Children educated"), ("120+", "Elders cared for"),
                                                 ("2,000+", "Medical camps patients"), ("15", "Years of service")]):
            ImpactStat.objects.get_or_create(label=label, defaults={"value": value, "display_order": order})
        for section in AboutSection.SectionType:
            AboutSection.objects.get_or_create(
                section_type=section.value,
                defaults={"title": section.label, "content": f"{section.label} — edit this in the dashboard."},
            )
        FAQ.objects.get_or_create(
            question="Is my donation tax-deductible?",
            defaults={"answer": "Yes. Donations qualify for deduction under Section 80G. Add your PAN to receive a receipt."},
        )
        for slug, title in [("privacy-policy", "Privacy Policy"), ("terms", "Terms & Conditions"),
                            ("refund-policy", "Refund Policy")]:
            PolicyPage.objects.get_or_create(slug=slug, defaults={"title": title, "body": f"{title} — to be written."})
        self.stdout.write("cms content: ok")

        if options["no_users"]:
            return
        User = get_user_model()
        for username, email, password, is_super in DEV_USERS:
            user, _ = User.objects.get_or_create(username=username)
            user.email = email
            user.first_name = user.first_name or username.split("_")[1].title()
            user.is_staff = True
            user.is_superuser = is_super
            user.is_active = True
            user.set_password(password)
            user.save()
            self.stdout.write(f"user: {email} ({'superadmin' if is_super else 'staff'})")
