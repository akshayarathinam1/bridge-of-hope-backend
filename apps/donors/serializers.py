"""Donor serializers."""

import re
from rest_framework import serializers
from .models import Donor


PAN_REGEX = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


class DonorSerializer(serializers.ModelSerializer):
    """Used when creating/updating a donor during checkout."""

    class Meta:
        model = Donor
        fields = [
            "id", "full_name", "email", "phone",
            "address_line1", "address_line2", "city", "state",
            "pincode", "country", "pan_number", "wants_updates",
        ]
        read_only_fields = ["id"]

    def validate_pan_number(self, value: str) -> str:
        if value:
            value = value.upper().strip()
            if not PAN_REGEX.match(value):
                raise serializers.ValidationError(
                    "Invalid PAN format. Expected format: ABCDE1234F"
                )
        return value

    def validate_phone(self, value: str) -> str:
        # Strip spaces and dashes
        cleaned = re.sub(r"[\s\-]", "", value)
        if cleaned and not re.match(r"^\+?[0-9]{10,13}$", cleaned):
            raise serializers.ValidationError("Enter a valid phone number.")
        return cleaned


class DonorPublicSerializer(serializers.ModelSerializer):
    """Read-only donor info returned to the frontend after checkout."""

    class Meta:
        model = Donor
        fields = ["id", "full_name", "email"]
