"""Receipt serializers."""

from rest_framework import serializers
from .models import Receipt


class ReceiptSerializer(serializers.ModelSerializer):
    donor_name = serializers.CharField(source="donation.donor.full_name", read_only=True)
    donor_email = serializers.CharField(source="donation.donor.email", read_only=True)
    amount_inr = serializers.FloatField(source="donation.amount_inr", read_only=True)
    campaign_name = serializers.CharField(source="donation.campaign.name", read_only=True)
    payment_id = serializers.CharField(source="donation.razorpay_payment_id", read_only=True)

    class Meta:
        model = Receipt
        fields = [
            "id", "receipt_number", "financial_year",
            "donor_name", "donor_email", "amount_inr",
            "campaign_name", "payment_id",
            "status", "email_sent_at", "created_at",
        ]
