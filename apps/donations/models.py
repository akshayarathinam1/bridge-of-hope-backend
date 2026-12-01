"""
Donations app models.
Tracks every donation order, payment event, and subscription.
All amounts are stored in paise (1 INR = 100 paise).
"""

import secrets
import uuid
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.campaigns.models import Campaign
from apps.donors.models import Donor

# Unambiguous characters for the bank-transfer reference code (no 0/O, 1/I/L)
REFERENCE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
BANK_TRANSFER = "bank_transfer"


def generate_reference_code() -> str:
    """Short code the donor writes in the bank transfer remarks, e.g. BOH-7F3K2."""
    return "BOH-" + "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(5))


class Donation(models.Model):
    """
    Represents a single donation attempt (one-time or a subscription cycle).
    One row is created when the donor submits the form.
    The status moves: CREATED → PAID (or FAILED / REFUNDED).
    """

    class Frequency(models.TextChoices):
        ONE_TIME = "one_time", _("One-Time")
        MONTHLY = "monthly", _("Monthly")

    class Status(models.TextChoices):
        CREATED = "created", _("Created")           # Order created, payment pending
        PAID = "paid", _("Paid")                     # Payment captured
        FAILED = "failed", _("Failed")               # Payment failed
        REFUNDED = "refunded", _("Refunded")         # Full refund issued
        PARTIALLY_REFUNDED = "partially_refunded", _("Partially Refunded")

    # Identity
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Relationships
    donor = models.ForeignKey(Donor, on_delete=models.PROTECT, related_name="donations")
    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, related_name="donations")

    # Amount — stored in paise
    amount_paise = models.PositiveBigIntegerField(
        help_text="Donation amount in paise (1 INR = 100 paise)"
    )
    refunded_paise = models.PositiveBigIntegerField(
        default=0,
        help_text="Amount refunded in paise"
    )

    # Payment details
    frequency = models.CharField(max_length=10, choices=Frequency.choices, default=Frequency.ONE_TIME)
    status = models.CharField(max_length=25, choices=Status.choices, default=Status.CREATED)
    is_anonymous = models.BooleanField(
        default=False,
        help_text="Donor asked to stay anonymous: hidden from lists, reports and the dashboard",
    )
    # From the Razorpay payment entity (payment.captured / payment.failed webhooks)
    payment_method = models.CharField(
        max_length=20, blank=True, help_text="upi, card, netbanking, wallet, or bank_transfer"
    )
    failure_reason = models.CharField(max_length=500, blank=True)

    # Manual bank transfer (temporary launch flow, see BankTransferView)
    reference_code = models.CharField(
        max_length=12, unique=True, null=True, blank=True,
        help_text="Code the donor puts in the transfer remarks, e.g. BOH-7F3K2",
    )
    bank_reference = models.CharField(
        max_length=64, blank=True, db_index=True,
        help_text="UTR / transaction ID of the bank transfer",
    )
    bank_reference_submitted_at = models.DateTimeField(null=True, blank=True)

    # Razorpay identifiers
    razorpay_order_id = models.CharField(max_length=100, unique=True, db_index=True, blank=True, null=True)
    razorpay_payment_id = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    razorpay_subscription_id = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    razorpay_signature = models.CharField(max_length=255, blank=True)

    # Subscription linkage — monthly donations link back to a parent subscription
    subscription = models.ForeignKey(
        "Subscription",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="donation_cycles",
    )

    # Campaign total updated flag (prevents double-counting)
    campaign_total_updated = models.BooleanField(
        default=False,
        help_text="True once this donation has been added to campaign raised total"
    )

    # Metadata
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=500, blank=True)
    notes = models.JSONField(default=dict, blank=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Donation"
        verbose_name_plural = "Donations"
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["donor", "status"]),
        ]

    def __str__(self):
        return f"₹{self.amount_inr} by {self.donor} [{self.status}]"

    @property
    def amount_inr(self) -> float:
        return self.amount_paise / 100

    @property
    def refunded_inr(self) -> float:
        return self.refunded_paise / 100

    @property
    def is_paid(self) -> bool:
        return self.status == self.Status.PAID

    @property
    def is_bank_transfer(self) -> bool:
        return self.payment_method == BANK_TRANSFER

    @property
    def payment_reference(self) -> str:
        """Razorpay payment ID, or the bank UTR for a manual transfer (shown on receipts)."""
        return self.razorpay_payment_id or self.bank_reference or self.reference_code or ""

    @property
    def net_amount_paise(self) -> int:
        """Amount after refunds."""
        return self.amount_paise - self.refunded_paise


class Subscription(models.Model):
    """
    Tracks a Razorpay subscription (monthly giving plan).
    Each billing cycle creates a new Donation row linked here.
    """

    class Status(models.TextChoices):
        CREATED = "created", _("Created")
        AUTHENTICATED = "authenticated", _("Authenticated")
        ACTIVE = "active", _("Active")
        PAUSED = "paused", _("Paused")
        HALTED = "halted", _("Halted")
        CANCELLED = "cancelled", _("Cancelled")
        COMPLETED = "completed", _("Completed")
        EXPIRED = "expired", _("Expired")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    donor = models.ForeignKey(Donor, on_delete=models.PROTECT, related_name="subscriptions")
    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, related_name="subscriptions")

    # Monthly amount
    amount_paise = models.PositiveBigIntegerField()

    # Razorpay
    razorpay_subscription_id = models.CharField(max_length=100, unique=True, db_index=True)
    razorpay_plan_id = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CREATED)

    total_cycles = models.PositiveIntegerField(default=0, help_text="0 = until cancelled")
    paid_cycles = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Subscription"
        verbose_name_plural = "Subscriptions"

    def __str__(self):
        return f"Sub {self.razorpay_subscription_id} - ₹{self.amount_paise // 100}/mo"


class PaymentEvent(models.Model):
    """
    Raw Razorpay webhook event log.
    Storing the raw payload allows replaying or auditing any event.
    The razorpay_event_id has a UNIQUE constraint for idempotency.
    """

    razorpay_event_id = models.CharField(
        max_length=100, unique=True, db_index=True,
        help_text="Unique Razorpay event ID — prevents duplicate processing"
    )
    event_type = models.CharField(max_length=100, db_index=True)
    payload = models.JSONField(help_text="Raw Razorpay webhook payload")

    processed = models.BooleanField(default=False)
    processing_error = models.TextField(blank=True)

    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at"]
        verbose_name = "Payment Event"
        verbose_name_plural = "Payment Events"

    def __str__(self):
        return f"{self.event_type} [{self.razorpay_event_id}]"
