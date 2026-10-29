"""Donors admin."""

from django.contrib import admin
from .models import Donor


@admin.register(Donor)
class DonorAdmin(admin.ModelAdmin):
    list_display = ["full_name", "email", "phone", "pan_masked", "donation_count", "created_at"]
    list_filter = ["created_at", "wants_updates", "country"]
    search_fields = ["full_name", "email", "phone", "pan_number"]
    readonly_fields = ["created_at", "updated_at", "consent_given_at"]
    ordering = ["-created_at"]

    fieldsets = (
        ("Personal Info", {
            "fields": ("full_name", "email", "phone")
        }),
        ("Address", {
            "fields": ("address_line1", "address_line2", "city", "state", "pincode", "country")
        }),
        ("Tax Details", {
            "fields": ("pan_number",),
            "description": "PAN is required for 80G receipts on donations above ₹2,000"
        }),
        ("Preferences", {
            "fields": ("wants_updates", "consent_given_at")
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",)
        }),
    )

    def pan_masked(self, obj):
        """Show PAN with middle digits masked for security."""
        if obj.pan_number:
            return f"{obj.pan_number[:3]}****{obj.pan_number[-1]}"
        return "—"
    pan_masked.short_description = "PAN"

    def donation_count(self, obj):
        return obj.donations.count()
    donation_count.short_description = "Donations"
