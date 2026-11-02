"""Content admin — all site content manageable from Django admin."""

from django.contrib import admin
from .models import (
    HeroSection, ImpactStat, AboutSection, TeamMember,
    Program, GalleryImage, Event, FAQ, PolicyPage,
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


@admin.register(Program)
class ProgramAdmin(admin.ModelAdmin):
    list_display = ["name", "tagline", "display_order", "is_active"]
    list_editable = ["display_order", "is_active"]
    prepopulated_fields = {"slug": ("name",)}
    ordering = ["display_order"]


@admin.register(GalleryImage)
class GalleryImageAdmin(admin.ModelAdmin):
    list_display = ["title", "category", "display_order", "is_active", "uploaded_at"]
    list_filter = ["category", "is_active"]
    list_editable = ["display_order", "is_active"]
    ordering = ["display_order"]


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["title", "event_date", "status", "is_featured", "location"]
    list_filter = ["status", "is_featured"]
    prepopulated_fields = {"slug": ("title",)}
    ordering = ["-event_date"]


@admin.register(FAQ)
class FAQAdmin(admin.ModelAdmin):
    list_display = ["question", "display_order", "is_active"]
    list_editable = ["display_order", "is_active"]
    ordering = ["display_order"]
