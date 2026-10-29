"""Donations admin."""

import requests
from base64 import b64encode

from django.conf import settings
from django.contrib import admin
from django.utils.html import format_html
from .models import Donation, Subscription, PaymentEvent


@admin.register(Donation)
class DonationAdmin(admin.ModelAdmin):
    list_display = [
        "short_id", "donor_name", "campaign", "amount_inr_display",
        "frequency", "colored_status", "created_at"
    ]
    list_filter = ["status", "frequency", "campaign", "created_at"]
    search_fields = [
        "donor__full_name", "donor__email",
        "razorpay_order_id", "razorpay_payment_id"
    ]
    readonly_fields = [
        "id", "razorpay_order_id", "razorpay_payment_id",
        "razorpay_subscription_id", "razorpay_signature",
        "ip_address", "user_agent", "paid_at", "created_at", "updated_at",
    ]
    ordering = ["-created_at"]
    date_hierarchy = "created_at"
    actions = ["issue_refund"]

    fieldsets = (
        ("Donation Info", {
            "fields": ("id", "donor", "campaign", "amount_paise", "frequency", "status")
        }),
        ("Razorpay", {
            "fields": (
                "razorpay_order_id", "razorpay_payment_id",
                "razorpay_subscription_id", "razorpay_signature"
            )
        }),
        ("Refund", {
            "fields": ("refunded_paise",)
        }),
        ("Meta", {
            "fields": ("ip_address", "user_agent", "paid_at", "created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )

    def short_id(self, obj):
        return str(obj.id)[:8]
    short_id.short_description = "ID"

    def donor_name(self, obj):
        return obj.donor.full_name
    donor_name.short_description = "Donor"

    def amount_inr_display(self, obj):
        return f"₹{obj.amount_inr:,.0f}"
    amount_inr_display.short_description = "Amount"

    def colored_status(self, obj):
        colors = {
            "paid": "#27ae60",
            "created": "#f39c12",
            "failed": "#e74c3c",
            "refunded": "#8e44ad",
            "partially_refunded": "#2980b9",
        }
        color = colors.get(obj.status, "#95a5a6")
        return format_html(
            '<span style="color:{};font-weight:bold;">{}</span>',
            color, obj.get_status_display()
        )
    colored_status.short_description = "Status"

    @admin.action(description="Refund selected donations via Razorpay")
    def issue_refund(self, request, queryset):
        """Issue refunds via Razorpay REST API directly."""
        credentials = f"{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}"
        auth_header = {"Authorization": f"Basic {b64encode(credentials.encode()).decode()}"}
        refunded = 0
        for donation in queryset.filter(status=Donation.Status.PAID):
            try:
                resp = requests.post(
                    f"https://api.razorpay.com/v1/payments/{donation.razorpay_payment_id}/refund",
                    json={"amount": donation.amount_paise, "notes": {"reason": "Admin-initiated refund"}},
                    headers=auth_header,
                    timeout=10,
                )
                resp.raise_for_status()
                donation.status = Donation.Status.REFUNDED
                donation.refunded_paise = donation.amount_paise
                donation.save(update_fields=["status", "refunded_paise", "updated_at"])
                refunded += 1
            except Exception as e:
                self.message_user(request, f"Refund failed for {donation.id}: {e}", level="error")
        if refunded:
            self.message_user(request, f"Refunded {refunded} donation(s) successfully.")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ["donor", "campaign", "amount_inr_display", "status", "paid_cycles", "created_at"]
    list_filter = ["status", "campaign"]
    search_fields = ["donor__email", "razorpay_subscription_id"]
    readonly_fields = ["id", "razorpay_subscription_id", "razorpay_plan_id", "created_at", "updated_at"]

    def amount_inr_display(self, obj):
        return f"₹{obj.amount_paise // 100:,}/mo"
    amount_inr_display.short_description = "Monthly Amount"


@admin.register(PaymentEvent)
class PaymentEventAdmin(admin.ModelAdmin):
    list_display = ["razorpay_event_id", "event_type", "processed", "received_at"]
    list_filter = ["event_type", "processed"]
    search_fields = ["razorpay_event_id", "event_type"]
    readonly_fields = ["razorpay_event_id", "event_type", "payload", "processed", "received_at", "processed_at"]

    def has_add_permission(self, request):
        return False  # Events only come from Razorpay webhooks
