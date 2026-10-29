"""Campaigns views."""

from rest_framework import generics, filters
from rest_framework.permissions import AllowAny
from django_filters.rest_framework import DjangoFilterBackend
from .models import Campaign
from .serializers import CampaignListSerializer, CampaignDetailSerializer


class CampaignListView(generics.ListAPIView):
    """
    GET /api/v1/campaigns/
    Returns active campaigns for the donation form and homepage.
    Public endpoint — no authentication required.
    """

    serializer_class = CampaignListSerializer
    permission_classes = [AllowAny]
    authentication_classes = []  # Skip JWT parsing — avoids 401 on expired tokens
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["status", "is_featured"]
    search_fields = ["name", "tagline"]
    ordering_fields = ["display_order", "raised_paise", "created_at"]

    def get_queryset(self):
        return Campaign.objects.filter(status=Campaign.Status.ACTIVE)


class CampaignDetailView(generics.RetrieveAPIView):
    """
    GET /api/v1/campaigns/<slug>/
    Returns full campaign detail including preset amounts.
    Public endpoint — no authentication required.
    """

    serializer_class = CampaignDetailSerializer
    permission_classes = [AllowAny]
    authentication_classes = []  # Skip JWT parsing
    lookup_field = "slug"

    def get_queryset(self):
        return Campaign.objects.filter(
            status=Campaign.Status.ACTIVE
        ).prefetch_related("preset_amounts")
