"""Content views — read-only APIs for the frontend."""

from rest_framework import generics
from rest_framework.permissions import AllowAny
from .models import (
    HeroSection, ImpactStat, AboutSection, TeamMember,
    Program, GalleryImage, Event, FAQ,
)
from .serializers import (
    HeroSectionSerializer, ImpactStatSerializer, AboutSectionSerializer,
    TeamMemberSerializer, ProgramSerializer, GalleryImageSerializer,
    EventSerializer, FAQSerializer,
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
    """GET /api/v1/content/programs/"""
    serializer_class = ProgramSerializer
    queryset = Program.objects.filter(is_active=True)
    permission_classes = [AllowAny]
    authentication_classes = []


class ProgramDetailView(generics.RetrieveAPIView):
    """GET /api/v1/content/programs/<slug>/"""
    serializer_class = ProgramSerializer
    queryset = Program.objects.filter(is_active=True)
    lookup_field = "slug"
    permission_classes = [AllowAny]
    authentication_classes = []


class GalleryImageListView(generics.ListAPIView):
    """GET /api/v1/content/gallery/"""
    serializer_class = GalleryImageSerializer
    queryset = GalleryImage.objects.filter(is_active=True)
    filterset_fields = ["category"]
    permission_classes = [AllowAny]
    authentication_classes = []


class EventListView(generics.ListAPIView):
    """GET /api/v1/content/events/"""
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
