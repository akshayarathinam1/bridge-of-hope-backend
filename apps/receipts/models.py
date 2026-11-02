"""Receipts models — 80G tax receipt tracking."""

import secrets

from django.db import models
from apps.donations.models import Donation


def generate_access_token() -> str:
    """Unguessable token for the public PDF download link."""
    return secrets.token_urlsafe(32)


def get_financial_year() -> str:
    """Return the current Indian financial year string, e.g. '2024-25'."""
    from django.utils import timezone
    now = timezone.now()
    year = now.year
    if now.month < 4:  # FY starts April 1
        return f"{year - 1}-{str(year)[2:]}"
    return f"{year}-{str(year + 1)[2:]}"


class ReceiptCounter(models.Model):
    """
    Per-FY sequential receipt number counter.
    Using a database row + select_for_update to generate gapless sequences.
    """
    financial_year = models.CharField(max_length=10, unique=True)
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "Receipt Counter"

    def __str__(self):
        return f"FY {self.financial_year}: {self.last_number}"

    @classmethod
    def next_number(cls, fy: str) -> int:
        """Atomically increment and return the next receipt number."""
        counter, _ = cls.objects.select_for_update().get_or_create(
            financial_year=fy,
            defaults={"last_number": 0}
        )
        counter.last_number += 1
        counter.save(update_fields=["last_number"])
        return counter.last_number


class Receipt(models.Model):
    """
    An 80G tax receipt linked to a donation.
    Receipt number format: BOH/2024-25/00042
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        GENERATED = "generated", "Generated"
        SENT = "sent", "Sent"
        CANCELLED = "cancelled", "Cancelled"

    donation = models.OneToOneField(
        Donation, on_delete=models.PROTECT, related_name="receipt"
    )

    # Receipt numbering
    financial_year = models.CharField(max_length=10)
    sequence_number = models.PositiveIntegerField()
    receipt_number = models.CharField(
        max_length=50, unique=True, db_index=True,
        help_text="Format: BOH/2024-25/00042"
    )

    # Receipt numbers are sequential, so the public download is keyed by this secret instead
    access_token = models.CharField(
        max_length=64, unique=True, default=generate_access_token, editable=False,
    )

    # PDF storage
    pdf_file = models.FileField(
        upload_to="receipts/%Y/%m/",
        null=True, blank=True,
        help_text="80G receipt PDF file"
    )
    pdf_url = models.URLField(blank=True, help_text="Signed URL for download")

    # Status
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    email_sent_at = models.DateTimeField(null=True, blank=True)
    sent_to_email = models.EmailField(blank=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Receipt (80G)"
        verbose_name_plural = "Receipts (80G)"
        unique_together = [("financial_year", "sequence_number")]

    def __str__(self):
        return self.receipt_number

    @classmethod
    def create_for_donation(cls, donation: Donation) -> "Receipt":
        """
        Generate a new 80G receipt for a paid donation.
        Called inside a transaction to ensure atomicity.
        """
        fy = get_financial_year()
        seq = ReceiptCounter.next_number(fy)
        receipt_number = f"BOH/{fy}/{seq:05d}"

        return cls.objects.create(
            donation=donation,
            financial_year=fy,
            sequence_number=seq,
            receipt_number=receipt_number,
            sent_to_email=donation.notes.get("donor", {}).get("email") or donation.donor.email,
        )
