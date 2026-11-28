"""Inquiries serializers."""

from rest_framework import serializers
from .models import Inquiry


class InquiryCreateSerializer(serializers.ModelSerializer):
    """Public form submission — validated but no auth required."""

    # The model's TextField has no limit; cap what anyone on the internet can store.
    message = serializers.CharField(max_length=5000)

    class Meta:
        model = Inquiry
        fields = [
            "full_name", "email", "phone", "organization",
            "inquiry_type", "subject", "message",
        ]

    def validate_message(self, value: str) -> str:
        if len(value.strip()) < 10:
            raise serializers.ValidationError("Please provide a more detailed message.")
        return value.strip()
