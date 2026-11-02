"""
Content CMS models.
Editable from Django admin — no developer needed for content updates.
"""

from django.db import models
from django.utils.translation import gettext_lazy as _


class HeroSection(models.Model):
    """Homepage hero banner — singleton pattern (only one active)."""

    title = models.CharField(max_length=200)
    subtitle = models.CharField(max_length=300, blank=True)
    description = models.TextField(blank=True)
    cta_text = models.CharField(max_length=100, default="Donate Now")
    cta_link = models.CharField(max_length=200, default="/donate")
    background_image = models.ImageField(upload_to="content/hero/", null=True, blank=True)
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Hero Section"
        verbose_name_plural = "Hero Sections"

    def __str__(self):
        return self.title


class ImpactStat(models.Model):
    """Homepage impact counters (e.g. 500+ Children Educated)."""

    label = models.CharField(max_length=100, help_text="e.g. 'Children Educated'")
    value = models.CharField(max_length=50, help_text="e.g. '500+' or '₹12L'")
    icon = models.CharField(max_length=100, blank=True, help_text="Emoji or icon class")
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order"]
        verbose_name = "Impact Stat"

    def __str__(self):
        return f"{self.value} {self.label}"


class AboutSection(models.Model):
    """About us content — mission, vision, story."""

    class SectionType(models.TextChoices):
        MISSION = "mission", _("Our Mission")
        VISION = "vision", _("Our Vision")
        STORY = "story", _("Our Story")
        VALUES = "values", _("Our Values")

    section_type = models.CharField(max_length=20, choices=SectionType.choices, unique=True)
    title = models.CharField(max_length=200)
    content = models.TextField()
    image = models.ImageField(upload_to="content/about/", null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "About Section"

    def __str__(self):
        return self.get_section_type_display()


class TeamMember(models.Model):
    """Board of trustees / team members."""

    name = models.CharField(max_length=200)
    role = models.CharField(max_length=200)
    bio = models.TextField(blank=True)
    photo = models.ImageField(upload_to="content/team/", null=True, blank=True)
    linkedin = models.URLField(blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order"]
        verbose_name = "Team Member"

    def __str__(self):
        return f"{self.name} — {self.role}"


class Program(models.Model):
    """Programs / initiatives page items."""

    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=200)
    tagline = models.CharField(max_length=300, blank=True)
    description = models.TextField()
    icon = models.CharField(max_length=100, blank=True)
    cover_image = models.ImageField(upload_to="content/programs/", null=True, blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["display_order"]
        verbose_name = "Program"

    def __str__(self):
        return self.name


class GalleryImage(models.Model):
    """Photo gallery."""

    title = models.CharField(max_length=200, blank=True)
    caption = models.CharField(max_length=500, blank=True)
    image = models.ImageField(upload_to="content/gallery/%Y/%m/")
    program = models.ForeignKey(
        "Program", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="gallery_images",
        help_text="Program area this photo belongs to (used by the gallery filter)",
    )
    category = models.CharField(
        max_length=50, blank=True,
        help_text="e.g. 'education', 'healthcare', 'events'"
    )
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["display_order", "-uploaded_at"]
        verbose_name = "Gallery Image"

    def __str__(self):
        return self.title or f"Gallery #{self.pk}"


class Event(models.Model):
    """Upcoming and past events."""

    class Status(models.TextChoices):
        UPCOMING = "upcoming", _("Upcoming")
        ONGOING = "ongoing", _("Ongoing")
        COMPLETED = "completed", _("Completed")

    slug = models.SlugField(unique=True)
    title = models.CharField(max_length=200)
    description = models.TextField()
    cover_image = models.ImageField(upload_to="content/events/", null=True, blank=True)
    location = models.CharField(max_length=300, blank=True)
    event_date = models.DateTimeField()
    end_date = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UPCOMING)
    is_featured = models.BooleanField(default=False)
    registration_link = models.URLField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-event_date"]
        verbose_name = "Event"

    def __str__(self):
        return self.title


class FAQ(models.Model):
    """Frequently asked questions for the donate page."""

    question = models.CharField(max_length=500)
    answer = models.TextField()
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order"]
        verbose_name = "FAQ"
        verbose_name_plural = "FAQs"

    def __str__(self):
        return self.question


class PolicyPage(models.Model):
    """Legal pages — privacy policy, terms, refund policy."""

    slug = models.SlugField(unique=True, help_text="e.g. 'privacy-policy', 'terms', 'refund-policy'")
    title = models.CharField(max_length=200)
    body = models.TextField(help_text="HTML or Markdown, rendered by the frontend")
    is_published = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title"]
        verbose_name = "Policy Page"

    def __str__(self):
        return self.title
