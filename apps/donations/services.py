"""
Donation domain helpers shared by the API views, the webhook handler and Django admin.
Each helper is safe to call more than once for the same event (idempotent).
"""

import logging

from django.db import IntegrityError, transaction
from django.db.models import F, Value
from django.db.models.functions import Greatest
from django.utils import timezone

from apps.campaigns.models import Campaign
from apps.donors.models import Donor
from .models import BANK_TRANSFER, Donation, generate_reference_code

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


def get_or_create_donor(data: dict) -> Donor:
    """
    Match an existing donor by email but never update it: anyone can type any
    email, so a public endpoint must not change another person's stored name,
    PAN or address.
    """
    wants_updates = data.get("wants_updates", False)
    donor, _ = Donor.objects.get_or_create(
        email=data["email"],
        defaults={
            "full_name": data["full_name"],
            "phone": data.get("phone", ""),
            "address_line1": data.get("address_line1", ""),
            "address_line2": data.get("address_line2", ""),
            "city": data.get("city", ""),
            "state": data.get("state", ""),
            "pincode": data.get("pincode", ""),
            "pan_number": data.get("pan_number", ""),
            "wants_updates": wants_updates,
            # Only when the donor ticked the updates box; never assumed.
            "consent_given_at": timezone.now() if wants_updates else None,
        },
    )
    return donor


def pending_donation_fields(data: dict, donor: Donor, ip_address: str | None, user_agent: str) -> dict:
    """Fields shared by every new CREATED donation, whatever the payment route."""
    return {
        "donor": donor,
        "campaign": data["campaign_slug"],  # already resolved to a Campaign by the serializer
        "amount_paise": data["amount"] * 100,
        "status": Donation.Status.CREATED,
        "frequency": Donation.Frequency.ONE_TIME,
        "is_anonymous": data.get("is_anonymous", False),
        # The updates choice is kept per donation too, because an existing donor is never changed here.
        "notes": {"donor": build_donor_snapshot(data), "wants_updates": data.get("wants_updates", False)},
        "ip_address": ip_address or None,
        "user_agent": (user_agent or "")[:500],
    }


def create_bank_transfer_donation(data: dict, ip_address: str | None, user_agent: str) -> Donation:
    """Create a pending bank-transfer donation with a unique reference code."""
    donor = get_or_create_donor(data)
    fields = pending_donation_fields(data, donor, ip_address, user_agent)
    for attempt in range(5):
        try:
            with transaction.atomic():
                return Donation.objects.create(
                    payment_method=BANK_TRANSFER,
                    reference_code=generate_reference_code(),
                    **fields,
                )
        except IntegrityError:
            if attempt == 4:
                raise
    raise RuntimeError("unreachable")


class DonationStateError(Exception):
    """The donation is not in a state that allows this action."""


def mark_bank_transfer_paid(donation_id, bank_reference: str = "") -> Donation:
    """
    Admin confirmed the money arrived: mark PAID, add to the campaign total once
    and queue the 80G receipt. Raises DonationStateError if not a pending transfer.
    """
    from apps.celery_tasks.tasks import send_donation_receipt

    with transaction.atomic():
        donation = Donation.objects.select_for_update().get(pk=donation_id)
        if not donation.is_bank_transfer or donation.status != Donation.Status.CREATED:
            raise DonationStateError("Only a pending bank-transfer donation can be marked as paid.")

        donation.status = Donation.Status.PAID
        donation.paid_at = timezone.now()
        update_fields = ["status", "paid_at", "updated_at"]
        if bank_reference:
            donation.bank_reference = bank_reference
            update_fields.append("bank_reference")
        donation.save(update_fields=update_fields)
        add_to_campaign_total(donation)

        donation_id_str = str(donation.id)
        transaction.on_commit(lambda: send_donation_receipt.delay(donation_id_str))

    logger.info("Bank transfer donation %s marked paid", donation.id)
    return donation


def mark_bank_transfer_failed(donation_id, reason: str) -> Donation:
    """Admin found no matching transfer: mark FAILED with the reason."""
    with transaction.atomic():
        donation = Donation.objects.select_for_update().get(pk=donation_id)
        if not donation.is_bank_transfer or donation.status != Donation.Status.CREATED:
            raise DonationStateError("Only a pending bank-transfer donation can be marked as failed.")
        donation.status = Donation.Status.FAILED
        donation.failure_reason = reason[:500]
        donation.save(update_fields=["status", "failure_reason", "updated_at"])
    return donation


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
