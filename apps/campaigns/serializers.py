"""Campaigns serializers."""

from rest_framework import serializers
from .models import Campaign, PresetAmount


class PresetAmountSerializer(serializers.ModelSerializer):
    amount_inr = serializers.IntegerField(read_only=True)

    class Meta:
        model = PresetAmount
        fields = ["id", "amount_paise", "amount_inr", "label", "is_default"]


class CampaignListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for listing campaigns (cards on homepage / featured causes)."""

    goal_inr = serializers.FloatField(read_only=True)
    raised_inr = serializers.FloatField(read_only=True)
    progress_percent = serializers.FloatField(read_only=True)
    program = serializers.SlugRelatedField(slug_field="slug", read_only=True)

    class Meta:
        model = Campaign
        fields = [
            "id", "slug", "name", "tagline", "description", "cover_image", "program",
            "goal_inr", "raised_inr", "progress_percent",
            "donor_count", "status", "is_featured",
        ]


class CampaignDetailSerializer(serializers.ModelSerializer):
    """Full detail serializer including preset amounts."""

    goal_inr = serializers.FloatField(read_only=True)
    raised_inr = serializers.FloatField(read_only=True)
    progress_percent = serializers.FloatField(read_only=True)
    preset_amounts = PresetAmountSerializer(many=True, read_only=True)
    program = serializers.SlugRelatedField(slug_field="slug", read_only=True)

    class Meta:
        model = Campaign
        fields = [
            "id", "slug", "name", "tagline", "description", "cover_image", "program",
            "icon", "goal_inr", "raised_inr", "progress_percent",
            "donor_count", "status", "is_featured", "allow_custom_amount",
            "preset_amounts", "ends_at", "created_at",
        ]
