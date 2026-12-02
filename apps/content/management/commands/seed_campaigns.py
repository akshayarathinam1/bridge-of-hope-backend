"""
Seed the five core programs and donation campaigns if they do not exist yet.
Safe to run in production on every deploy (idempotent via get_or_create).

    python manage.py seed_campaigns
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.campaigns.models import Campaign, PresetAmount
from apps.content.management.commands.seed_dev import PRESETS_INR, PROGRAM_PAGE_TEXT, PROGRAMS
from apps.content.models import Program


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
        self.stdout.write(f"seed_campaigns: {created_count} created, {len(PROGRAMS)} total")
