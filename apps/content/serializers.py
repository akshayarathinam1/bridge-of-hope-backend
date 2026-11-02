"""Content serializers."""

from rest_framework import serializers
from .models import (
    HeroSection, ImpactStat, AboutSection, TeamMember,
    Program, GalleryImage, Event, FAQ, PolicyPage,
)


class HeroSectionSerializer(serializers.ModelSerializer):
    class Meta:
        model = HeroSection
        fields = ["id", "title", "subtitle", "description", "cta_text", "cta_link", "background_image"]


class ImpactStatSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImpactStat
        fields = ["id", "label", "value", "icon"]


class AboutSectionSerializer(serializers.ModelSerializer):
    class Meta:
        model = AboutSection
        fields = ["id", "section_type", "title", "content", "image"]


class TeamMemberSerializer(serializers.ModelSerializer):
    class Meta:
        model = TeamMember
        fields = ["id", "name", "role", "bio", "photo", "linkedin"]


class ProgramSerializer(serializers.ModelSerializer):
    class Meta:
        model = Program
        fields = ["id", "slug", "name", "tagline", "description", "icon", "cover_image"]


class GalleryImageSerializer(serializers.ModelSerializer):
    program = serializers.SlugRelatedField(slug_field="slug", read_only=True)

    class Meta:
        model = GalleryImage
        fields = ["id", "title", "caption", "image", "program", "category"]


class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = [
            "id", "slug", "title", "description", "cover_image",
            "location", "event_date", "end_date", "status",
            "is_featured", "registration_link",
        ]


class FAQSerializer(serializers.ModelSerializer):
    class Meta:
        model = FAQ
        fields = ["id", "question", "answer"]


class PolicyPageSerializer(serializers.ModelSerializer):
    class Meta:
        model = PolicyPage
        fields = ["slug", "title", "body", "updated_at"]
