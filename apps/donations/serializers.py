"""Donation serializers."""

from rest_framework import serializers
from django.conf import settings

from apps.donors.serializers import DonorSerializer
from apps.donors.models import Donor
from apps.campaigns.models import Campaign
from .models import Donation, Subscription


class CreateOrderSerializer(serializers.Serializer):
    """
    Input serializer for POST /api/v1/donations/create-order/
    Validates the donor info, amount, campaign, and frequency.
    """

    # Donor info
    full_name = serializers.CharField(max_length=200)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=15, required=False, allow_blank=True)
    address_line1 = serializers.CharField(max_length=255, required=False, allow_blank=True)
    address_line2 = serializers.CharField(max_length=255, required=False, allow_blank=True)
    city = serializers.CharField(max_length=100, required=False, allow_blank=True)
    state = serializers.CharField(max_length=100, required=False, allow_blank=True)
    pincode = serializers.CharField(max_length=10, required=False, allow_blank=True)
    pan_number = serializers.CharField(max_length=10, required=False, allow_blank=True)
    wants_updates = serializers.BooleanField(default=True)
    is_anonymous = serializers.BooleanField(default=False, help_text="Hide the donor's name in public and staff views")

    # Donation details
    amount = serializers.IntegerField(
        min_value=settings.MIN_DONATION_AMOUNT,
        max_value=settings.MAX_DONATION_AMOUNT,
        help_text="Amount in INR (not paise)"
    )
    campaign_slug = serializers.SlugField()
    frequency = serializers.ChoiceField(
        choices=Donation.Frequency.choices,
        default=Donation.Frequency.ONE_TIME
    )

    def validate_campaign_slug(self, value: str) -> Campaign:
        try:
            campaign = Campaign.objects.get(slug=value, status=Campaign.Status.ACTIVE)
        except Campaign.DoesNotExist:
            raise serializers.ValidationError("This campaign does not exist or is no longer active.")
        return campaign

    def validate_pan_number(self, value: str) -> str:
        import re
        if value:
            value = value.upper().strip()
            if not re.match(r"^[A-Z]{5}[0-9]{4}[A-Z]$", value):
                raise serializers.ValidationError("Invalid PAN format. Expected: ABCDE1234F")
        return value


class VerifyPaymentSerializer(serializers.Serializer):
    """
    Input for POST /api/v1/donations/verify/
    Sent by the frontend after Razorpay Checkout closes successfully.
    """
    razorpay_order_id = serializers.CharField()
    razorpay_payment_id = serializers.CharField()
    razorpay_signature = serializers.CharField()


class VerifySubscriptionSerializer(serializers.Serializer):
    """Verify a subscription payment."""
    razorpay_payment_id = serializers.CharField()
    razorpay_subscription_id = serializers.CharField()
    razorpay_signature = serializers.CharField()


class DonationSerializer(serializers.ModelSerializer):
    """Public-facing donation serializer (used in receipts / history)."""

    amount_inr = serializers.FloatField(read_only=True)
    campaign_name = serializers.CharField(source="campaign.name", read_only=True)
    donor_name = serializers.CharField(source="donor.full_name", read_only=True)

    class Meta:
        model = Donation
        fields = [
            "id", "donor_name", "campaign_name", "amount_inr",
            "frequency", "status", "created_at", "paid_at",
            "razorpay_order_id", "razorpay_payment_id",
        ]


class SubscriptionSerializer(serializers.ModelSerializer):
    amount_inr = serializers.SerializerMethodField()

    class Meta:
        model = Subscription
        fields = [
            "id", "campaign", "amount_inr", "status",
            "total_cycles", "paid_cycles", "created_at",
            "razorpay_subscription_id",
        ]

    def get_amount_inr(self, obj) -> float:
        return obj.amount_paise / 100
