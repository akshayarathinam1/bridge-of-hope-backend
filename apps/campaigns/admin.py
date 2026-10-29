"""Campaigns admin."""

from django.contrib import admin
from django.utils.html import format_html
from .models import Campaign, PresetAmount


class PresetAmountInline(admin.TabularInline):
    model = PresetAmount
    extra = 3
    fields = ["amount_paise", "label", "is_default"]


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = [
        "name", "status", "is_featured", "progress_bar",
        "raised_inr_display", "goal_inr_display", "donor_count"
    ]
    list_filter = ["status", "is_featured"]
    search_fields = ["name", "tagline"]
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ["raised_paise", "donor_count", "progress_percent", "created_at", "updated_at"]
    inlines = [PresetAmountInline]
    ordering = ["display_order"]

    fieldsets = (
        ("Campaign Info", {
            "fields": ("name", "slug", "tagline", "description", "cover_image", "icon")
        }),
        ("Fundraising", {
            "fields": ("goal_paise", "raised_paise", "donor_count", "progress_percent")
        }),
        ("Settings", {
            "fields": ("status", "is_featured", "allow_custom_amount", "display_order", "ends_at")
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )

    def progress_bar(self, obj):
        pct = obj.progress_percent
        color = "#27ae60" if pct >= 75 else "#f39c12" if pct >= 40 else "#e74c3c"
        return format_html(
            '<div style="width:100px;background:#eee;border-radius:4px;">'
            '<div style="width:{pct}%;background:{color};height:12px;border-radius:4px;"></div>'
            '</div> {pct}%',
            pct=pct, color=color
        )
    progress_bar.short_description = "Progress"

    def raised_inr_display(self, obj):
        return f"₹{obj.raised_inr:,.0f}"
    raised_inr_display.short_description = "Raised"

    def goal_inr_display(self, obj):
        return f"₹{obj.goal_inr:,.0f}"
    goal_inr_display.short_description = "Goal"


@admin.register(PresetAmount)
class PresetAmountAdmin(admin.ModelAdmin):
    list_display = ["campaign", "amount_inr_display", "label", "is_default"]
    list_filter = ["campaign", "is_default"]

    def amount_inr_display(self, obj):
        return f"₹{obj.amount_inr}"
    amount_inr_display.short_description = "Amount (INR)"
