"""Campaigns app models - donation causes and their fundraising progress."""

from django.db import models
from django.utils.translation import gettext_lazy as _


class Campaign(models.Model):
    """
    A fundraising cause / campaign.
    Tracks goal and raised amounts. Raised is updated atomically
    by the webhook handler to prevent double-counting.
    """

    class Status(models.TextChoices):
        ACTIVE = "active", _("Active")
        PAUSED = "paused", _("Paused")
        COMPLETED = "completed", _("Completed")
        ARCHIVED = "archived", _("Archived")

    # Identification
    slug = models.SlugField(unique=True, help_text="URL-friendly identifier")
    name = models.CharField(max_length=200)
    tagline = models.CharField(max_length=300, blank=True)
    description = models.TextField()
    program = models.ForeignKey(
        "content.Program", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="campaigns",
        help_text="Program area this campaign funds",
    )

    # Display
    cover_image = models.ImageField(upload_to="campaigns/covers/", null=True, blank=True)
    icon = models.CharField(max_length=100, blank=True, help_text="Icon class or emoji")
    display_order = models.PositiveIntegerField(default=0)

    # Financials (stored in paise to avoid floating-point issues)
    goal_paise = models.PositiveBigIntegerField(
        help_text="Fundraising goal in paise (1 INR = 100 paise)"
    )
    raised_paise = models.PositiveBigIntegerField(
        default=0,
        help_text="Amount raised so far in paise — updated atomically"
    )
    donor_count = models.PositiveIntegerField(default=0)

    # Status
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    is_featured = models.BooleanField(default=False)
    allow_custom_amount = models.BooleanField(default=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    ends_at = models.DateTimeField(null=True, blank=True, help_text="Optional campaign end date")

    class Meta:
        ordering = ["display_order", "-created_at"]
        verbose_name = "Campaign"
        verbose_name_plural = "Campaigns"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        # Strip leading/trailing slashes and whitespace from slug
        if self.slug:
            self.slug = self.slug.strip("/").strip()
        super().save(*args, **kwargs)

    # ------------------------------------------------------------------
    # Computed helpers (in INR for display)
    # ------------------------------------------------------------------
    @property
    def goal_inr(self) -> float:
        return self.goal_paise / 100

    @property
    def raised_inr(self) -> float:
        return self.raised_paise / 100

    @property
    def progress_percent(self) -> float:
        if not self.goal_paise or self.raised_paise is None:
            return 0.0
        return round(min((self.raised_paise / self.goal_paise) * 100, 100), 2)

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE


class PresetAmount(models.Model):
    """Suggested donation amounts shown in the donate form for a campaign."""

    campaign = models.ForeignKey(
        Campaign,
        on_delete=models.CASCADE,
        related_name="preset_amounts",
    )
    amount_paise = models.PositiveBigIntegerField(help_text="Amount in paise")
    label = models.CharField(max_length=100, blank=True, help_text="e.g. 'Feed a child for a month'")
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ["amount_paise"]
        unique_together = [("campaign", "amount_paise")]

    def __str__(self):
        return f"₹{self.amount_paise // 100} for {self.campaign.name}"

    @property
    def amount_inr(self) -> int:
        return self.amount_paise // 100
