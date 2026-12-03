"""
Seed the five core programs and donation campaigns if they do not exist yet.
Safe to run in production on every deploy (idempotent via get_or_create).

    python manage.py seed_campaigns
"""

from datetime import datetime, timedelta, timezone

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.campaigns.models import Campaign, PresetAmount
from apps.content.management.commands.seed_dev import PRESETS_INR, PROGRAM_PAGE_TEXT, PROGRAMS
from apps.content.models import Program

# The website's fundraisers (src/lib/campaign.ts in the frontend uses these slugs).
BLIND_CAMPAIGNS = [
    # slug, name, tagline, description
    ("blind-children", "Blind Children Campaign", "Give a blind child the power to learn.",
     "Braille kits, white canes and eye check-ups for blind children."),
    ("blind-new-dresses", "New Dresses for Visually Impaired Children", "Gift a new dress.",
     "New dresses for visually impaired children."),
    ("blind-braille-kits", "Braille Kits for Blind Children", "Help a blind child read and write.",
     "Braille kits for blind children."),
    ("blind-white-canes", "White Canes for Blind Children", "Help a blind child walk to school safely.",
     "White canes for blind children."),
    ("blind-eye-check-ups", "Eye Check-ups for Children", "Help find out if a child's sight can be helped.",
     "Eye check-ups for blind children."),
]

# The campaign and all four gifts run in December 2026 (end of 31 December, Indian time).
DECEMBER_END = datetime(2026, 12, 31, 23, 59, tzinfo=timezone(timedelta(hours=5, minutes=30)))
ENDS_AT = dict.fromkeys(
    ("blind-children", "blind-new-dresses", "blind-braille-kits", "blind-white-canes", "blind-eye-check-ups"),
    DECEMBER_END,
)


class Command(BaseCommand):
    help = "Seed core programs and donation campaigns (idempotent, safe in production)."

    @transaction.atomic
    def handle(self, *args, **options):
        created_count = 0
        for order, (slug, name, tagline, icon, goal_inr) in enumerate(PROGRAMS):
            page_tagline, page_description = PROGRAM_PAGE_TEXT[slug]
            program, _ = Program.objects.get_or_create(
                slug=slug,
                defaults={
                    "name": name,
                    "tagline": page_tagline,
                    "icon": icon,
                    "display_order": order,
                    "description": page_description,
                },
            )
            campaign, created = Campaign.objects.get_or_create(
                slug=slug,
                defaults={
                    "name": name,
                    "tagline": tagline,
                    "icon": icon,
                    "program": program,
                    "description": f"Support our {name.lower()} work.",
                    "goal_paise": goal_inr * 100,
                    "display_order": order,
                    "is_featured": order < 4,
                },
            )
            if created:
                created_count += 1
                PresetAmount.objects.bulk_create(
                    PresetAmount(campaign=campaign, amount_paise=amt * 100, label=label, is_default=default)
                    for amt, label, default in PRESETS_INR
                )

        # Goals stay 0 until real ones are set; the website hides the progress bar until then.
        for slug, name, tagline, description in BLIND_CAMPAIGNS:
            _, created = Campaign.objects.get_or_create(
                slug=slug,
                defaults={
                    "name": name,
                    "tagline": tagline,
                    "description": description,
                    "goal_paise": 0,
                    "is_featured": True,
                    "ends_at": ENDS_AT.get(slug),
                },
            )
            created_count += created
        total = len(PROGRAMS) + len(BLIND_CAMPAIGNS)
        self.stdout.write(f"seed_campaigns: {created_count} created, {total} total")
