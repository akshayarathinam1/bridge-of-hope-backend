"""Campaigns views."""

from rest_framework import generics, filters
from rest_framework.permissions import AllowAny
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from .models import Campaign
from .serializers import CampaignListSerializer, CampaignDetailSerializer


@extend_schema(parameters=[OpenApiParameter("program", OpenApiTypes.STR, description="Program slug")])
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
        qs = Campaign.objects.filter(status=Campaign.Status.ACTIVE)
        # ?program=<program-slug> — causes under one program area
        program = self.request.query_params.get("program")
        if program:
            qs = qs.filter(program__slug=program)
        return qs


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
