"""
Donation domain helpers shared by the API views, the webhook handler and Django admin.
Each helper is safe to call more than once for the same event (idempotent).
"""

import logging

from django.db import transaction
from django.db.models import F, Value
from django.db.models.functions import Greatest

from apps.campaigns.models import Campaign
from .models import Donation

logger = logging.getLogger(__name__)

# Donor fields copied onto each donation at checkout. The 80G receipt is printed
# from this snapshot, so an anonymous checkout can never rewrite the details
# printed on another donor's receipts.
DONOR_SNAPSHOT_FIELDS = [
    "full_name", "email", "phone", "address_line1", "address_line2",
    "city", "state", "pincode", "pan_number",
]


def build_donor_snapshot(data: dict) -> dict:
    return {field: data.get(field, "") or "" for field in DONOR_SNAPSHOT_FIELDS}


def add_to_campaign_total(donation: Donation) -> None:
    """Add a paid donation to its campaign total exactly once."""
    updated = Donation.objects.filter(
        pk=donation.pk, campaign_total_updated=False
    ).update(campaign_total_updated=True)
    if updated:
        Campaign.objects.filter(pk=donation.campaign_id).update(
            raised_paise=F("raised_paise") + donation.amount_paise,
            donor_count=F("donor_count") + 1,
        )
        donation.campaign_total_updated = True


def apply_refund(donation_id, refund_id: str, amount_paise: int) -> bool:
    """
    Record a Razorpay refund against a donation exactly once per refund id.
    Returns True if the refund was applied now, False if it was already recorded.
    """
    with transaction.atomic():
        donation = Donation.objects.select_for_update().get(pk=donation_id)
        refund_ids = donation.notes.get("refund_ids", [])
        if refund_id in refund_ids:
            return False

        amount_paise = min(amount_paise, donation.amount_paise - donation.refunded_paise)
        donation.refunded_paise += amount_paise
        donation.status = (
            Donation.Status.REFUNDED
            if donation.refunded_paise >= donation.amount_paise
            else Donation.Status.PARTIALLY_REFUNDED
        )
        donation.notes = {**donation.notes, "refund_ids": refund_ids + [refund_id]}
        donation.save(update_fields=["refunded_paise", "status", "notes", "updated_at"])

        if donation.campaign_total_updated and amount_paise:
            Campaign.objects.filter(pk=donation.campaign_id).update(
                raised_paise=Greatest(F("raised_paise") - amount_paise, Value(0)),
            )

    logger.info("Refund %s of %s paise applied to donation %s", refund_id, amount_paise, donation_id)
    return True
