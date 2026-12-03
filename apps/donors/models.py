"""Donor profile models."""

from django.db import models
from django.utils.translation import gettext_lazy as _


class Donor(models.Model):
    """
    Stores donor personal details.
    PAN is required for 80G receipts above ₹2,000.
    We store only what's legally required — DPDP Act compliance.
    """

    # Contact
    full_name = models.CharField(max_length=200)
    email = models.EmailField(unique=True, db_index=True)
    phone = models.CharField(max_length=15, blank=True)

    # Address (required for 80G certificate)
    address_line1 = models.CharField(max_length=255, blank=True)
    address_line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    pincode = models.CharField(max_length=10, blank=True)
    country = models.CharField(max_length=100, default="India")

    # Tax details
    pan_number = models.CharField(
        max_length=10, blank=True, db_index=True,
        help_text="Required for 80G exemption (donations above ₹2,000 by CBDT rule)"
    )

    # Preferences
    wants_updates = models.BooleanField(
        default=False,
        help_text="Donor consented to receiving impact updates"
    )
    consent_given_at = models.DateTimeField(
        null=True, blank=True,
        help_text="When the donor agreed to updates; empty if they did not (DPDP Act)"
    )

    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Donor"
        verbose_name_plural = "Donors"

    def __str__(self):
        return f"{self.full_name} <{self.email}>"

    @property
    def full_address(self) -> str:
        parts = filter(None, [
            self.address_line1, self.address_line2,
            self.city, self.state, self.pincode, self.country
        ])
        return ", ".join(parts)

    @property
    def has_pan(self) -> bool:
        return bool(self.pan_number)
