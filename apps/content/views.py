"""Content views — read-only APIs for the frontend."""

from django.conf import settings
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from .models import (
    HeroSection, ImpactStat, AboutSection, TeamMember,
    Program, GalleryImage, Event, FAQ, PolicyPage,
)
from .serializers import (
    HeroSectionSerializer, ImpactStatSerializer, AboutSectionSerializer,
    TeamMemberSerializer, ProgramSerializer, ProgramListSerializer,
    GalleryImageSerializer, EventSerializer, FAQSerializer, PolicyPageSerializer,
)


class HeroSectionView(generics.ListAPIView):
    """GET /api/v1/content/hero/ — active hero banners."""
    serializer_class = HeroSectionSerializer
    queryset = HeroSection.objects.filter(is_active=True)
    pagination_class = None
    permission_classes = [AllowAny]
    authentication_classes = []


class ImpactStatListView(generics.ListAPIView):
    """GET /api/v1/content/impact-stats/"""
    serializer_class = ImpactStatSerializer
    queryset = ImpactStat.objects.filter(is_active=True)
    pagination_class = None
    permission_classes = [AllowAny]
    authentication_classes = []


class AboutSectionListView(generics.ListAPIView):
    """GET /api/v1/content/about/"""
    serializer_class = AboutSectionSerializer
    queryset = AboutSection.objects.all()
    pagination_class = None
    permission_classes = [AllowAny]
    authentication_classes = []


class TeamMemberListView(generics.ListAPIView):
    """GET /api/v1/content/team/"""
    serializer_class = TeamMemberSerializer
    queryset = TeamMember.objects.filter(is_active=True)
    pagination_class = None
    permission_classes = [AllowAny]
    authentication_classes = []


class ProgramListView(generics.ListAPIView):
    """GET /api/v1/content/programs/ — lightweight list (no stats)."""
    serializer_class = ProgramListSerializer
    queryset = Program.objects.filter(is_active=True)
    pagination_class = None
    permission_classes = [AllowAny]
    authentication_classes = []


class ProgramDetailView(generics.RetrieveAPIView):
    """GET /api/v1/content/programs/<slug>/ — full detail including stats."""
    serializer_class = ProgramSerializer
    queryset = Program.objects.filter(is_active=True).prefetch_related("stats")
    lookup_field = "slug"
    permission_classes = [AllowAny]
    authentication_classes = []


@extend_schema(parameters=[OpenApiParameter("program", OpenApiTypes.STR, description="Program slug")])
class GalleryImageListView(generics.ListAPIView):
    """
    GET /api/v1/content/gallery/
    Optional filters: ?program=<slug>  or  ?category=<category>
    """
    serializer_class = GalleryImageSerializer
    filterset_fields = ["category"]
    permission_classes = [AllowAny]
    authentication_classes = []

    def get_queryset(self):
        qs = GalleryImage.objects.filter(is_active=True).select_related("program")
        program = self.request.query_params.get("program")
        if program:
            qs = qs.filter(program__slug=program)
        return qs


class GalleryCategoryListView(APIView):
    """
    GET /api/v1/content/gallery/categories/

    Returns the list of distinct category values that have at least one
    active gallery image, plus their human-readable labels.
    Used by the frontend to build gallery filter tabs dynamically.

    Response:
        [
          { "value": "education",     "label": "Education" },
          { "value": "events",        "label": "Events" },
          ...
        ]
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request, *args, **kwargs):
        from .models import GalleryImage

        # Build a lookup of value → label from the Category choices
        label_map = dict(GalleryImage.Category.choices)

        # Get distinct non-blank categories that have active images
        used = (
            GalleryImage.objects
            .filter(is_active=True)
            .exclude(category="")
            .values_list("category", flat=True)
            .distinct()
            .order_by("category")
        )

        categories = [
            {"value": cat, "label": label_map.get(cat, cat.replace("-", " ").title())}
            for cat in used
        ]
        return Response(categories)


class EventListView(generics.ListAPIView):
    """GET /api/v1/content/events/?status=upcoming&is_featured=true"""
    serializer_class = EventSerializer
    queryset = Event.objects.all()
    filterset_fields = ["status", "is_featured"]
    permission_classes = [AllowAny]
    authentication_classes = []


class EventDetailView(generics.RetrieveAPIView):
    """GET /api/v1/content/events/<slug>/"""
    serializer_class = EventSerializer
    queryset = Event.objects.all()
    lookup_field = "slug"
    permission_classes = [AllowAny]
    authentication_classes = []


class FAQListView(generics.ListAPIView):
    """GET /api/v1/content/faqs/"""
    serializer_class = FAQSerializer
    queryset = FAQ.objects.filter(is_active=True)
    pagination_class = None
    permission_classes = [AllowAny]
    authentication_classes = []


class PolicyPageDetailView(generics.RetrieveAPIView):
    """GET /api/v1/content/pages/<slug>/ — privacy-policy, terms, refund-policy"""
    serializer_class = PolicyPageSerializer
    queryset = PolicyPage.objects.filter(is_published=True)
    lookup_field = "slug"
    permission_classes = [AllowAny]
    authentication_classes = []


class SiteInfoView(APIView):
    """
    GET /api/v1/content/site-info/
    Organisation details for the header/footer and contact page (from ORG_* settings).
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request, *args, **kwargs):
        return Response({
            "name": settings.ORG_NAME,
            "email": settings.ORG_EMAIL,
            "phone": settings.ORG_PHONE,
            "address": settings.ORG_ADDRESS,
            "pan": settings.ORG_PAN,
            "registration_80g": settings.ORG_80G_REG_NO,
            "registration_12a": settings.ORG_12A_REG_NO,
            "darpan_id": settings.ORG_DARPAN_ID,
        })


class ContentVersionView(APIView):
    """
    GET /api/v1/content/version/ → {"version": <int>}
    Changes whenever website content is saved or deleted (apps/content/signals.py). Open pages on
    the public site poll this every few seconds and re-render when it changes. A cache read, so it
    isn't throttled.
    """
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request, *args, **kwargs):
        from .signals import content_version

        response = Response({"version": content_version()})
        response["Cache-Control"] = "no-store"
        return response
