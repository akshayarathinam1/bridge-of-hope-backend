"""Content admin — all site content manageable from Django admin."""

from django.contrib import admin
from .models import (
    HeroSection, ImpactStat, AboutSection, TeamMember,
    Program, ProgramStat, GalleryImage, Event, FAQ, PolicyPage,
)


@admin.register(PolicyPage)
class PolicyPageAdmin(admin.ModelAdmin):
    list_display = ["title", "slug", "is_published", "updated_at"]
    list_editable = ["is_published"]
    prepopulated_fields = {"slug": ("title",)}


@admin.register(HeroSection)
class HeroSectionAdmin(admin.ModelAdmin):
    list_display = ["title", "is_active", "updated_at"]
    list_editable = ["is_active"]


@admin.register(ImpactStat)
class ImpactStatAdmin(admin.ModelAdmin):
    list_display = ["value", "label", "icon", "display_order", "is_active"]
    list_editable = ["display_order", "is_active"]
    ordering = ["display_order"]


@admin.register(AboutSection)
class AboutSectionAdmin(admin.ModelAdmin):
    list_display = ["section_type", "title", "updated_at"]


@admin.register(TeamMember)
class TeamMemberAdmin(admin.ModelAdmin):
    list_display = ["name", "role", "display_order", "is_active"]
    list_editable = ["display_order", "is_active"]
    ordering = ["display_order"]


class ProgramStatInline(admin.TabularInline):
    """Inline editor for program impact stats (shown inside the Program edit page)."""
    model = ProgramStat
    extra = 3
    max_num = 6
    fields = ["value", "label", "display_order"]


@admin.register(Program)
class ProgramAdmin(admin.ModelAdmin):
    list_display = ["name", "tagline", "display_order", "is_active"]
    list_editable = ["display_order", "is_active"]
    prepopulated_fields = {"slug": ("name",)}
    ordering = ["display_order"]
    inlines = [ProgramStatInline]


@admin.register(GalleryImage)
class GalleryImageAdmin(admin.ModelAdmin):
    list_display = ["title", "category", "program", "display_order", "is_active", "uploaded_at"]
    list_filter = ["category", "program", "is_active"]
    list_editable = ["display_order", "is_active"]
    ordering = ["display_order"]


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["title", "event_date", "time_label", "status", "is_featured", "location"]
    list_filter = ["status", "is_featured"]
    list_editable = ["status", "is_featured"]
    prepopulated_fields = {"slug": ("title",)}
    ordering = ["-event_date"]
    fieldsets = (
        (None, {
            "fields": ("slug", "title", "description", "cover_image"),
        }),
        ("Date & Time", {
            "fields": ("event_date", "end_date", "time_label"),
            "description": (
                "Set 'Time Label' to a readable string like '9:00 AM – 2:00 PM'. "
                "If left blank, the time is derived automatically from Event Date and End Date."
            ),
        }),
        ("Details", {
            "fields": ("location", "status", "is_featured", "registration_link"),
        }),
    )


@admin.register(FAQ)
class FAQAdmin(admin.ModelAdmin):
    list_display = ["question", "display_order", "is_active"]
    list_editable = ["display_order", "is_active"]
    ordering = ["display_order"]
