"""Receipts admin."""

from django.contrib import admin
from django.utils.html import format_html
from .models import Receipt, ReceiptCounter


@admin.register(Receipt)
class ReceiptAdmin(admin.ModelAdmin):
    list_display = [
        "receipt_number", "donor_name", "amount_display",
        "colored_status", "email_sent_at", "created_at",
    ]
    list_filter = ["status", "financial_year", "created_at"]
    search_fields = ["receipt_number", "donation__donor__full_name", "donation__donor__email"]
    readonly_fields = [
        "receipt_number", "financial_year", "sequence_number",
        "donation", "pdf_file", "sent_to_email", "email_sent_at",
        "created_at", "updated_at",
    ]
    ordering = ["-created_at"]
    date_hierarchy = "created_at"

    def donor_name(self, obj):
        return obj.donation.donor.full_name
    donor_name.short_description = "Donor"

    def amount_display(self, obj):
        return f"₹{obj.donation.amount_inr:,.0f}"
    amount_display.short_description = "Amount"

    def colored_status(self, obj):
        colors = {
            "sent": "#27ae60",
            "generated": "#f39c12",
            "pending": "#95a5a6",
            "cancelled": "#e74c3c",
        }
        color = colors.get(obj.status, "#95a5a6")
        return format_html(
            '<span style="color:{};font-weight:bold;">{}</span>',
            color, obj.get_status_display()
        )
    colored_status.short_description = "Status"

    def has_add_permission(self, request):
        return False  # Receipts are system-generated only


@admin.register(ReceiptCounter)
class ReceiptCounterAdmin(admin.ModelAdmin):
    list_display = ["financial_year", "last_number"]
    readonly_fields = ["financial_year", "last_number"]

    def has_add_permission(self, request):
        return False
