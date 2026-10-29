"""Inquiries admin."""

from django.contrib import admin
from django.utils.html import format_html
from .models import Inquiry


@admin.register(Inquiry)
class InquiryAdmin(admin.ModelAdmin):
    list_display = ["subject", "full_name", "inquiry_type", "colored_status", "created_at"]
    list_filter = ["inquiry_type", "status", "created_at"]
    search_fields = ["full_name", "email", "subject", "message"]
    readonly_fields = ["full_name", "email", "phone", "organization", "ip_address", "created_at"]
    ordering = ["-created_at"]
    date_hierarchy = "created_at"

    fieldsets = (
        ("Sender", {
            "fields": ("full_name", "email", "phone", "organization")
        }),
        ("Inquiry", {
            "fields": ("inquiry_type", "subject", "message")
        }),
        ("Response", {
            "fields": ("status", "admin_notes")
        }),
        ("Meta", {
            "fields": ("ip_address", "created_at"),
            "classes": ("collapse",)
        }),
    )

    def colored_status(self, obj):
        colors = {
            "new": "#e74c3c",
            "in_progress": "#f39c12",
            "responded": "#27ae60",
            "closed": "#95a5a6",
        }
        color = colors.get(obj.status, "#95a5a6")
        return format_html(
            '<span style="color:{};font-weight:bold;">{}</span>',
            color, obj.get_status_display()
        )
    colored_status.short_description = "Status"
