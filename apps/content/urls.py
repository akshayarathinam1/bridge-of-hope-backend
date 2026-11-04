"""Content URL configuration."""

from django.urls import path
from . import views

app_name = "content"

urlpatterns = [
    path("hero/", views.HeroSectionView.as_view(), name="hero"),
    path("impact-stats/", views.ImpactStatListView.as_view(), name="impact-stats"),
    path("about/", views.AboutSectionListView.as_view(), name="about"),
    path("team/", views.TeamMemberListView.as_view(), name="team"),
    path("programs/", views.ProgramListView.as_view(), name="program-list"),
    path("programs/<slug:slug>/", views.ProgramDetailView.as_view(), name="program-detail"),
    # Gallery — list must come before categories to avoid slug match conflict
    path("gallery/", views.GalleryImageListView.as_view(), name="gallery"),
    path("gallery/categories/", views.GalleryCategoryListView.as_view(), name="gallery-categories"),
    path("events/", views.EventListView.as_view(), name="event-list"),
    path("events/<slug:slug>/", views.EventDetailView.as_view(), name="event-detail"),
    path("faqs/", views.FAQListView.as_view(), name="faqs"),
    path("pages/<slug:slug>/", views.PolicyPageDetailView.as_view(), name="page-detail"),
    path("site-info/", views.SiteInfoView.as_view(), name="site-info"),
    path("version/", views.ContentVersionView.as_view(), name="content-version"),
]
