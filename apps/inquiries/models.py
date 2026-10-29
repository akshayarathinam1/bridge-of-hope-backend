"""Inquiries models — contact form and CSR partnership submissions."""

from django.db import models
from django.utils.translation import gettext_lazy as _


class Inquiry(models.Model):
    """General contact form or CSR partnership inquiry."""

    class InquiryType(models.TextChoices):
        GENERAL = "general", _("General Inquiry")
        VOLUNTEER = "volunteer", _("Volunteer")
        CSR = "csr", _("CSR Partnership")
        DONATION = "donation", _("Donation Query")
        MEDIA = "media", _("Media / Press")
        OTHER = "other", _("Other")

    class Status(models.TextChoices):
        NEW = "new", _("New")
        IN_PROGRESS = "in_progress", _("In Progress")
        RESPONDED = "responded", _("Responded")
        CLOSED = "closed", _("Closed")

    # Sender info
    full_name = models.CharField(max_length=200)
    email = models.EmailField()
    phone = models.CharField(max_length=15, blank=True)
    organization = models.CharField(max_length=200, blank=True, help_text="For CSR inquiries")

    # Content
    inquiry_type = models.CharField(max_length=20, choices=InquiryType.choices, default=InquiryType.GENERAL)
    subject = models.CharField(max_length=300)
    message = models.TextField()

    # Status
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    admin_notes = models.TextField(blank=True, help_text="Internal notes (not visible to sender)")

    # Meta
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Inquiry"
        verbose_name_plural = "Inquiries"

    def __str__(self):
        return f"{self.get_inquiry_type_display()}: {self.subject} — {self.full_name}"
