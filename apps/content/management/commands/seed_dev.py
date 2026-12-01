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
# Program page text from the public site's original pages. Programs are only created with it:
# after that the dashboard owns the text, so re-running the seed doesn't overwrite edits.
PROGRAM_PAGE_TEXT = {
    "education": (
        "Every Child Deserves a Chance to Learn.",
        "Education opens doors to opportunity, confidence, and a brighter future. We aim to support "
        "children in accessing learning opportunities and building a strong foundation for life.",
    ),
    "child-orphan-care": (
        "Every Child Deserves Care and Compassion.",
        "Every child deserves to feel safe, valued, and supported. We aim to support children in need by "
        "focusing on their well-being, essential needs, and opportunities for a better future.",
    ),
    "elderly-care": (
        "Every Elder Deserves Dignity and Respect.",
        "Older adults deserve care, comfort, and companionship. We aim to support elderly people in need "
        "and promote a life filled with dignity, respect, and compassion.",
    ),
    "medical-support": (
        "Healthcare Is a Need, Not a Privilege.",
        "Access to healthcare can make a meaningful difference in people's lives. We aim to support "
        "individuals and families facing medical difficulties through essential assistance and community "
        "health initiatives.",
    ),
    "social-services": (
        "A Small Act of Kindness Can Create Lasting Change.",
        "A helping hand can bring hope when it matters most. Through social service, we aim to support "
        "individuals and families facing challenges and contribute to stronger, more caring communities.",
    ),
}
# About page text from the public site's original page (Site text → About page in the dashboard).
# Paragraphs are separated by a blank line; Values is one "Name: description" line per value.
ABOUT_PAGE_TEXT = {
    "story": (
        "Building a Better Tomorrow, Together",
        "At Bridge of Hope, we believe that every person deserves the opportunity to live with dignity, "
        "hope, and purpose.\n\n"
        "We work to support individuals and communities through education, child care, senior citizen "
        "support, medical assistance, and social service initiatives. Our aim is not only to provide "
        "immediate support, but also to create opportunities that can help people move towards a better future.",
    ),
    "mission": (
        "Turning Compassion Into Action",
        "Our mission is to serve people and communities in need by creating opportunities, providing "
        "essential support, and working towards a more caring and inclusive society.",
    ),
    "vision": (
        "A Future Filled With Hope",
        "We envision a society where every child has access to education, every senior citizen can live "
        "with dignity, and people facing difficult circumstances can find the support they need.",
    ),
    "values": (
        "Our Values",
        "Compassion: We listen, understand, and respond with empathy to people facing difficult circumstances.\n"
        "Dignity: Every person we serve deserves respect, regardless of their circumstances.\n"
        "Integrity: We believe trust is built through honesty, responsibility, and transparency.\n"
        "Service: We are committed to putting people and communities at the heart of everything we do.\n"
        "Community: Lasting change happens when people come together. We believe everyone has a role to play.",
    ),
}
PRESETS_INR = [(500, "", False), (1000, "", True), (2500, "", False), (5000, "", False)]

DEV_USERS = [
    # username, email, password, is_superuser
    ("dev_superadmin", "superadmin@example.test", "Hope-dev-super-2026", True),
    ("dev_staff", "staff@example.test", "Hope-dev-staff-2026", False),
    # Akshaya's own Super Admin login for local development.
    ("akshaya", "rathinamakshaya4@gmail.com", "Hope-fekAyysMy4GK", True),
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
            page_tagline, page_description = PROGRAM_PAGE_TEXT[slug]
            program, _ = Program.objects.get_or_create(
                slug=slug,
                defaults={"name": name, "tagline": page_tagline, "icon": icon, "display_order": order,
                          "description": page_description},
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
            title, content = ABOUT_PAGE_TEXT[section.value]
            AboutSection.objects.get_or_create(
                section_type=section.value, defaults={"title": title, "content": content},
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
            # "dev_staff" → "Staff"; a username without "_" (e.g. "akshaya") is used as-is.
            user.first_name = user.first_name or username.split("_")[-1].title()
            user.is_staff = True
            user.is_superuser = is_super
            user.is_active = True
            user.set_password(password)
            user.save()
            self.stdout.write(f"user: {email} ({'superadmin' if is_super else 'staff'})")
