"""Admin dashboard API URL configuration — mounted at /api/v1/admin/."""

from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

app_name = "admin_api"

router = SimpleRouter()
router.register("campaigns", views.AdminCampaignViewSet, basename="campaign")
router.register("inquiries", views.AdminInquiryViewSet, basename="inquiry")
router.register("content/hero", views.AdminHeroSectionViewSet, basename="content-hero")
router.register("content/impact-stats", views.AdminImpactStatViewSet, basename="content-impact-stat")
router.register("content/about", views.AdminAboutSectionViewSet, basename="content-about")
router.register("content/team", views.AdminTeamMemberViewSet, basename="content-team")
router.register("content/programs", views.AdminProgramViewSet, basename="content-program")
router.register("content/gallery", views.AdminGalleryImageViewSet, basename="content-gallery")
router.register("content/events", views.AdminEventViewSet, basename="content-event")
router.register("content/faqs", views.AdminFAQViewSet, basename="content-faq")
router.register("content/pages", views.AdminPolicyPageViewSet, basename="content-page")

urlpatterns = [
    path("dashboard/", views.DashboardStatsView.as_view(), name="dashboard"),
    path("dashboard/trend/", views.DashboardTrendView.as_view(), name="dashboard-trend"),
    path("dashboard/stats/", views.DashboardOverviewStatsView.as_view(), name="dashboard-stats"),
    path("dashboard/causes/", views.DashboardCauseAllocationView.as_view(), name="dashboard-causes"),

    # Donations
    path("donations/", views.AdminDonationListView.as_view(), name="donation-list"),
    path("donations/export/", views.AdminDonationExportView.as_view(), name="donation-export"),
    path("donations/<uuid:pk>/", views.AdminDonationDetailView.as_view(), name="donation-detail"),
    path("donations/<uuid:pk>/refund/", views.AdminDonationRefundView.as_view(), name="donation-refund"),

    # Subscriptions
    path("subscriptions/", views.AdminSubscriptionListView.as_view(), name="subscription-list"),
    path("subscriptions/<uuid:pk>/cancel/", views.AdminSubscriptionCancelView.as_view(), name="subscription-cancel"),

    # Donors
    path("donors/", views.AdminDonorListView.as_view(), name="donor-list"),
    path("donors/export/", views.AdminDonorExportView.as_view(), name="donor-export"),
    path("donors/<int:pk>/", views.AdminDonorDetailView.as_view(), name="donor-detail"),

    # Receipts
    path("receipts/", views.AdminReceiptListView.as_view(), name="receipt-list"),
    path("receipts/<int:pk>/", views.AdminReceiptDetailView.as_view(), name="receipt-detail"),
    path("receipts/<int:pk>/download/", views.AdminReceiptDownloadView.as_view(), name="receipt-download"),
    path("receipts/<int:pk>/resend/", views.AdminReceiptActionView.as_view(receipt_action="resend"), name="receipt-resend"),
    path("receipts/<int:pk>/regenerate/", views.AdminReceiptActionView.as_view(receipt_action="regenerate"),
         name="receipt-regenerate"),

    # Users (SuperAdmin)
    path("users/", views.AdminUserListCreateView.as_view(), name="user-list"),
    path("users/<int:pk>/", views.AdminUserDetailView.as_view(), name="user-detail"),
    path("users/<int:pk>/deactivate/", views.AdminUserActiveView.as_view(activate=False), name="user-deactivate"),
    path("users/<int:pk>/activate/", views.AdminUserActiveView.as_view(activate=True), name="user-activate"),
    path("users/<int:pk>/resend-welcome/", views.AdminUserWelcomeView.as_view(), name="user-resend-welcome"),
] + router.urls
