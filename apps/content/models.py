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
    """
    Homepage impact counters (e.g. 500+ Children Educated).

    Icon naming convention — use one of these exact strings so the
    frontend can map it to the correct React icon component:
        FiSmile  |  FiBookOpen  |  FiHeart  |  FiAward
        FiUsers  |  FiActivity  |  FiHome   |  FiStar
    """

    label = models.CharField(max_length=100, help_text="e.g. 'Children Educated'")
    value = models.CharField(max_length=50, help_text="e.g. '500+' or '₹12L'")
    icon = models.CharField(
        max_length=100,
        blank=True,
        help_text=(
            "React icon name — use: FiSmile | FiBookOpen | FiHeart | FiAward | "
            "FiUsers | FiActivity | FiHome | FiStar"
        ),
    )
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


class ProgramStat(models.Model):
    """
    Impact statistics displayed on each program page and the donate page.
    Up to 3 stats per program are shown on the frontend.

    Example:
        value = "4,800+"   label = "Students Supported"
        value = "42"       label = "Partner Schools"
        value = "6,500+"   label = "Kits Delivered"
    """

    program = models.ForeignKey(
        Program,
        on_delete=models.CASCADE,
        related_name="stats",
    )
    value = models.CharField(max_length=50, help_text="e.g. '4,800+' or '₹12L'")
    label = models.CharField(max_length=100, help_text="e.g. 'Students Supported'")
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["display_order"]
        verbose_name = "Program Stat"
        verbose_name_plural = "Program Stats"

    def __str__(self):
        return f"{self.value} {self.label} — {self.program.name}"


class GalleryImage(models.Model):
    """Photo gallery."""

    class Category(models.TextChoices):
        EDUCATION = "education", _("Education")
        CHILD_CARE = "child-care", _("Child Care")
        ELDERLY_CARE = "elderly-care", _("Elderly Care")
        MEDICAL = "medical", _("Medical")
        SOCIAL_SERVICE = "social-service", _("Social Service")
        EVENTS = "events", _("Events")
        GENERAL = "general", _("General")

    title = models.CharField(max_length=200, blank=True)
    caption = models.CharField(max_length=500, blank=True)
    image = models.ImageField(upload_to="content/gallery/%Y/%m/")
    program = models.ForeignKey(
        "Program", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="gallery_images",
        help_text="Program area this photo belongs to (used by the gallery filter)",
    )
    category = models.CharField(
        max_length=50,
        blank=True,
        choices=Category.choices,
        help_text="Category used for the gallery filter tabs on the frontend",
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
    # Human-readable time label shown on event cards, e.g. "9:00 AM – 2:00 PM"
    time_label = models.CharField(
        max_length=100,
        blank=True,
        help_text="Readable time range shown on the event card, e.g. '9:00 AM – 2:00 PM'",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UPCOMING)
    is_featured = models.BooleanField(default=False)
    registration_link = models.URLField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-event_date"]
        verbose_name = "Event"

    def __str__(self):
        return self.title

    @property
    def display_time(self) -> str:
        """
        Returns time_label if set, otherwise derives a readable string
        from event_date (and end_date if present).
        """
        if self.time_label:
            return self.time_label
        fmt = "%I:%M %p"
        start = self.event_date.strftime(fmt).lstrip("0")
        if self.end_date:
            end = self.end_date.strftime(fmt).lstrip("0")
            return f"{start} – {end}"
        return start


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
