"""
Admin dashboard API (/api/v1/admin/).

Access is per capability (apps/accounts/permissions.py, mirrored in the dashboard's
src/lib/permissions.ts):
- Staff (is_staff)          → overview totals (no donor names), CMS content, enquiries,
                              campaign totals (read only)
- SuperAdmin (is_superuser) → also donations, donors, receipts, exports, refunds,
                              campaigns, subscriptions, user management
"""

import csv
import logging
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import HasCapability, has_capability
from apps.campaigns.models import Campaign
from apps.content.models import (
    HeroSection, ImpactStat, AboutSection, TeamMember,
    Program, GalleryImage, Event, FAQ, PolicyPage,
)
from apps.donations.models import Donation, Subscription
from apps.donations.razorpay_client import cancel_subscription, create_refund
from apps.donations.services import apply_refund
from apps.donors.models import Donor
from apps.inquiries.models import Inquiry
from apps.receipts.models import Receipt
from apps.receipts.views import receipt_file_response
from . import serializers as s

logger = logging.getLogger(__name__)
User = get_user_model()

# OpenAPI descriptions for views that do not use a serializer
ACTION_SCHEMA = extend_schema(request=None, responses={200: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT})
DATE_FILTERS = [
    OpenApiParameter("from_date", OpenApiTypes.DATE, description="Created on or after (YYYY-MM-DD)"),
    OpenApiParameter("to_date", OpenApiTypes.DATE, description="Created on or before (YYYY-MM-DD)"),
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def csv_safe(value) -> str:
    """
    Neutralise spreadsheet formula injection: donor-supplied text such as
    '=HYPERLINK(...)' would otherwise execute when the export is opened in Excel.
    """
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def csv_response(filename_prefix: str, header: list, rows) -> HttpResponse:
    response = HttpResponse(content_type="text/csv")
    filename = f"{filename_prefix}_{timezone.now().strftime('%Y%m%d_%H%M%S')}.csv"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow(header)
    for row in rows:
        writer.writerow([csv_safe(v) for v in row])
    return response


def filter_by_date(qs, request, field="created_at"):
    from_date = request.query_params.get("from_date")
    to_date = request.query_params.get("to_date")
    if from_date:
        qs = qs.filter(**{f"{field}__date__gte": from_date})
    if to_date:
        qs = qs.filter(**{f"{field}__date__lte": to_date})
    return qs


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

class DashboardStatsView(APIView):
    """GET /api/v1/admin/dashboard/ — KPIs, recent donations, 6-month trend."""
    permission_classes = [HasCapability("overview.totals")]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request, *args, **kwargs):
        paid = Donation.objects.filter(
            status__in=[Donation.Status.PAID, Donation.Status.PARTIALLY_REFUNDED, Donation.Status.REFUNDED]
        )
        totals = paid.aggregate(
            raised=Sum("amount_paise"), refunded=Sum("refunded_paise"), count=Count("id"),
        )
        net_raised_paise = (totals["raised"] or 0) - (totals["refunded"] or 0)

        recent = paid.select_related("donor", "campaign", "receipt").order_by("-paid_at", "-created_at")[:5]

        six_months_ago = timezone.now() - timedelta(days=180)
        monthly = (
            paid.filter(paid_at__gte=six_months_ago)
            .annotate(month=TruncMonth("paid_at"))
            .values("month")
            .annotate(total_paise=Sum("amount_paise"), count=Count("id"))
            .order_by("month")
        )

        return Response({
            "kpis": {
                "total_raised_inr": round(net_raised_paise / 100, 2),
                "total_donations_count": totals["count"] or 0,
                "total_donors_count": Donor.objects.count(),
                "active_campaigns_count": Campaign.objects.filter(status=Campaign.Status.ACTIVE).count(),
                "active_subscriptions_count": Subscription.objects.filter(status=Subscription.Status.ACTIVE).count(),
                "new_inquiries_count": Inquiry.objects.filter(status=Inquiry.Status.NEW).count(),
                "pending_receipts_count": Receipt.objects.exclude(
                    status__in=[Receipt.Status.SENT, Receipt.Status.CANCELLED]
                ).count(),
            },
            "recent_donations": (
                s.AdminDonationListSerializer(recent, many=True).data
                if has_capability(request.user, "donations.view") else []
            ),
            "monthly_trend": [
                {
                    "month": m["month"].strftime("%b %Y") if m["month"] else "Unknown",
                    "total_inr": round((m["total_paise"] or 0) / 100, 2),
                    "count": m["count"],
                }
                for m in monthly
            ],
        })


# ---------------------------------------------------------------------------
# Donations
# ---------------------------------------------------------------------------

class AdminDonationListView(generics.ListAPIView):
    """GET /api/v1/admin/donations/ — ?status=&frequency=&campaign__slug=&from_date=&to_date=&search="""
    serializer_class = s.AdminDonationListSerializer
    permission_classes = [HasCapability("donations.view")]
    filterset_fields = ["status", "frequency", "campaign__slug"]
    search_fields = ["donor__full_name", "donor__email", "donor__phone", "razorpay_order_id", "razorpay_payment_id"]
    ordering_fields = ["created_at", "paid_at", "amount_paise"]
    ordering = ["-created_at"]

    def get_queryset(self):
        qs = Donation.objects.select_related("donor", "campaign", "receipt")
        return filter_by_date(qs, self.request)


class AdminDonationDetailView(generics.RetrieveAPIView):
    """GET /api/v1/admin/donations/<uuid>/"""
    serializer_class = s.AdminDonationDetailSerializer
    permission_classes = [HasCapability("donations.view")]
    queryset = Donation.objects.select_related("donor", "campaign", "receipt")


class AdminDonationExportView(APIView):
    """GET /api/v1/admin/donations/export/ — CSV, same filters as the list. SuperAdmin only."""
    permission_classes = [HasCapability("donations.export")]

    @extend_schema(
        parameters=[
            OpenApiParameter("status", OpenApiTypes.STR),
            OpenApiParameter("frequency", OpenApiTypes.STR),
            OpenApiParameter("campaign__slug", OpenApiTypes.STR),
            *DATE_FILTERS,
        ],
        responses={(200, "text/csv"): OpenApiTypes.BINARY},
    )
    def get(self, request, *args, **kwargs):
        qs = Donation.objects.select_related("donor", "campaign", "receipt").order_by("-created_at")
        for param, field in [("status", "status"), ("frequency", "frequency"), ("campaign__slug", "campaign__slug")]:
            if request.query_params.get(param):
                qs = qs.filter(**{field: request.query_params[param]})
        qs = filter_by_date(qs, request)

        def rows():
            for d in qs.iterator(chunk_size=1000):
                receipt = getattr(d, "receipt", None)
                yield [
                    d.id, d.donor.full_name, d.donor.email, d.donor.phone, d.donor.pan_number,
                    d.campaign.name, d.amount_inr, d.refunded_inr, d.get_frequency_display(),
                    d.get_status_display(), d.razorpay_order_id or "", d.razorpay_payment_id or "",
                    receipt.receipt_number if receipt else "",
                    d.created_at.strftime("%Y-%m-%d %H:%M:%S") if d.created_at else "",
                    d.paid_at.strftime("%Y-%m-%d %H:%M:%S") if d.paid_at else "",
                ]

        return csv_response("donations_export", [
            "Donation ID", "Donor Name", "Donor Email", "Donor Phone", "PAN Number",
            "Campaign", "Amount (INR)", "Refunded (INR)", "Frequency", "Status",
            "Razorpay Order ID", "Razorpay Payment ID", "Receipt Number", "Date Created", "Date Paid",
        ], rows())


class AdminDonationRefundView(generics.GenericAPIView):
    """
    POST /api/v1/admin/donations/<uuid>/refund/  {amount_inr?, reason?}
    Full or partial refund via Razorpay. SuperAdmin only.
    A short lock blocks double-clicks; the refund is recorded once by refund id.
    """
    permission_classes = [HasCapability("transactions.refund")]
    serializer_class = s.AdminRefundSerializer
    queryset = Donation.objects.all()

    def post(self, request, *args, **kwargs):
        donation = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        if donation.status not in (Donation.Status.PAID, Donation.Status.PARTIALLY_REFUNDED) \
                or not donation.razorpay_payment_id:
            return Response(
                {"success": False, "message": "Only paid donations can be refunded."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        remaining = donation.amount_paise - donation.refunded_paise
        amount_inr = serializer.validated_data.get("amount_inr")
        amount_paise = int(amount_inr * 100) if amount_inr is not None else remaining
        if amount_paise > remaining:
            return Response(
                {"success": False, "message": f"Refund exceeds the refundable amount (₹{Decimal(remaining) / 100})."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        lock_key = f"refund-lock:{donation.pk}"
        if not cache.add(lock_key, 1, 60):
            return Response(
                {"success": False, "message": "A refund for this donation is already in progress."},
                status=status.HTTP_409_CONFLICT,
            )
        try:
            refund = create_refund(
                donation.razorpay_payment_id, amount_paise, serializer.validated_data.get("reason", ""),
            )
            apply_refund(donation.pk, refund["id"], refund.get("amount", amount_paise))
        except Exception as exc:
            logger.exception("Refund failed for donation %s: %s", donation.pk, exc)
            return Response(
                {"success": False, "message": "Razorpay refund failed. Please try again."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        finally:
            cache.delete(lock_key)

        donation.refresh_from_db()
        return Response({
            "success": True,
            "refund_id": refund["id"],
            "donation": s.AdminDonationDetailSerializer(donation).data,
        })


# ---------------------------------------------------------------------------
# Subscriptions
# ---------------------------------------------------------------------------

class AdminSubscriptionListView(generics.ListAPIView):
    """GET /api/v1/admin/subscriptions/"""
    serializer_class = s.AdminSubscriptionSerializer
    permission_classes = [HasCapability("subscriptions.manage")]
    filterset_fields = ["status", "campaign__slug"]
    search_fields = ["donor__full_name", "donor__email", "razorpay_subscription_id"]
    ordering_fields = ["created_at", "amount_paise", "paid_cycles"]
    ordering = ["-created_at"]
    queryset = Subscription.objects.select_related("donor", "campaign")


class AdminSubscriptionCancelView(generics.GenericAPIView):
    """POST /api/v1/admin/subscriptions/<uuid>/cancel/ — SuperAdmin only."""
    permission_classes = [HasCapability("subscriptions.manage")]
    queryset = Subscription.objects.all()

    @ACTION_SCHEMA
    def post(self, request, *args, **kwargs):
        subscription = self.get_object()
        if subscription.status in (Subscription.Status.CANCELLED, Subscription.Status.COMPLETED):
            return Response(
                {"success": False, "message": f"Subscription is already {subscription.status}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Cancel at Razorpay first: if that fails the donor would keep being charged,
        # so the local status must not say "cancelled".
        try:
            cancel_subscription(subscription.razorpay_subscription_id)
        except Exception as exc:
            logger.exception("Razorpay cancel failed for %s: %s", subscription.razorpay_subscription_id, exc)
            return Response(
                {"success": False, "message": "Razorpay could not cancel the subscription. Please try again."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        subscription.status = Subscription.Status.CANCELLED
        subscription.cancelled_at = timezone.now()
        subscription.save(update_fields=["status", "cancelled_at", "updated_at"])
        return Response({"success": True, "message": "Subscription cancelled."})


# ---------------------------------------------------------------------------
# Donors
# ---------------------------------------------------------------------------

def donors_with_totals(request):
    paid = Q(donations__status__in=[Donation.Status.PAID, Donation.Status.PARTIALLY_REFUNDED])
    qs = Donor.objects.annotate(
        total_paise=Sum("donations__amount_paise", filter=paid),
        paid_count=Count("donations", filter=paid),
    )
    has_pan = request.query_params.get("has_pan")
    if has_pan is not None:
        if has_pan.lower() in ("true", "1"):
            qs = qs.exclude(pan_number="")
        elif has_pan.lower() in ("false", "0"):
            qs = qs.filter(pan_number="")
    return qs


class AdminDonorListView(generics.ListAPIView):
    """GET /api/v1/admin/donors/ — ?city=&state=&wants_updates=&has_pan=&search="""
    serializer_class = s.AdminDonorListSerializer
    permission_classes = [HasCapability("donations.view")]
    filterset_fields = ["wants_updates", "city", "state"]
    search_fields = ["full_name", "email", "phone", "pan_number"]
    ordering_fields = ["created_at", "full_name", "total_paise"]
    ordering = ["-created_at"]

    def get_queryset(self):
        return donors_with_totals(self.request)


class AdminDonorDetailView(generics.RetrieveAPIView):
    """GET /api/v1/admin/donors/<id>/ — profile + donation history."""
    serializer_class = s.AdminDonorDetailSerializer
    permission_classes = [HasCapability("donations.view")]

    def get_queryset(self):
        return donors_with_totals(self.request)


class AdminDonorExportView(APIView):
    """GET /api/v1/admin/donors/export/ — CSV. SuperAdmin only."""
    permission_classes = [HasCapability("donations.export")]

    @extend_schema(
        parameters=[OpenApiParameter("has_pan", OpenApiTypes.BOOL)],
        responses={(200, "text/csv"): OpenApiTypes.BINARY},
    )
    def get(self, request, *args, **kwargs):
        qs = donors_with_totals(request).order_by("-created_at")

        def rows():
            for d in qs.iterator(chunk_size=1000):
                yield [
                    d.id, d.full_name, d.email, d.phone, d.address_line1, d.address_line2,
                    d.city, d.state, d.pincode, d.country, d.pan_number,
                    "Yes" if d.wants_updates else "No",
                    round((d.total_paise or 0) / 100, 2), d.paid_count or 0,
                    d.created_at.strftime("%Y-%m-%d %H:%M:%S") if d.created_at else "",
                ]

        return csv_response("donors_export", [
            "Donor ID", "Full Name", "Email", "Phone", "Address Line 1", "Address Line 2",
            "City", "State", "Pincode", "Country", "PAN Number", "Wants Updates",
            "Total Donated (INR)", "Donations Count", "Registered Date",
        ], rows())


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------

class AdminReceiptListView(generics.ListAPIView):
    """GET /api/v1/admin/receipts/ — ?financial_year=&status=&search="""
    serializer_class = s.AdminReceiptSerializer
    permission_classes = [HasCapability("donations.view")]
    filterset_fields = ["financial_year", "status"]
    search_fields = ["receipt_number", "donation__donor__full_name", "donation__donor__email", "sent_to_email"]
    ordering_fields = ["created_at", "sequence_number"]
    ordering = ["-created_at"]
    queryset = Receipt.objects.select_related("donation__donor", "donation__campaign")


class AdminReceiptDetailView(generics.RetrieveAPIView):
    """GET /api/v1/admin/receipts/<id>/"""
    serializer_class = s.AdminReceiptSerializer
    permission_classes = [HasCapability("donations.view")]
    queryset = Receipt.objects.select_related("donation__donor", "donation__campaign")


class AdminReceiptDownloadView(generics.GenericAPIView):
    """GET /api/v1/admin/receipts/<id>/download/"""
    permission_classes = [HasCapability("donations.view")]
    queryset = Receipt.objects.all()

    @extend_schema(responses={
        (200, "application/pdf"): OpenApiTypes.BINARY,
        202: OpenApiTypes.OBJECT,
    }, description="PDF in development; JSON with a signed `url` in production; 202 if not generated yet.")
    def get(self, request, *args, **kwargs):
        return receipt_file_response(self.get_object())


class AdminReceiptActionView(generics.GenericAPIView):
    """
    POST /api/v1/admin/receipts/<id>/resend/      — email the receipt again
    POST /api/v1/admin/receipts/<id>/regenerate/  — rebuild the PDF (same number) and email it
    """
    permission_classes = [HasCapability("donations.manage")]
    queryset = Receipt.objects.all()
    receipt_action = "resend"

    @extend_schema(request=None, responses={202: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT})
    def post(self, request, *args, **kwargs):
        from apps.celery_tasks.tasks import send_donation_receipt

        receipt = self.get_object()
        if receipt.status == Receipt.Status.CANCELLED:
            return Response(
                {"success": False, "message": "Cancelled receipts cannot be sent."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        send_donation_receipt.delay(
            str(receipt.donation_id),
            regenerate=self.receipt_action == "regenerate",
            resend=True,
        )
        return Response(
            {"success": True, "message": f"Receipt {receipt.receipt_number} queued to {self.receipt_action}."},
            status=status.HTTP_202_ACCEPTED,
        )


# ---------------------------------------------------------------------------
# Campaigns
# ---------------------------------------------------------------------------

class AdminCampaignViewSet(viewsets.ModelViewSet):
    """
    /api/v1/admin/campaigns/ — list (all statuses), create
    /api/v1/admin/campaigns/<id>/ — read, update, delete (only campaigns without donations)
    """
    serializer_class = s.AdminCampaignSerializer
    permission_classes = [HasCapability("overview.totals", write="campaigns.manage")]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    filterset_fields = ["status", "is_featured", "program__slug"]
    search_fields = ["name", "slug", "tagline"]
    ordering_fields = ["display_order", "created_at", "raised_paise"]
    queryset = Campaign.objects.select_related("program").prefetch_related("preset_amounts")

    def destroy(self, request, *args, **kwargs):
        campaign = self.get_object()
        if campaign.donations.exists() or campaign.subscriptions.exists():
            return Response(
                {"success": False, "message": "Campaign has donations; set status to 'archived' instead."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


# ---------------------------------------------------------------------------
# Inquiries
# ---------------------------------------------------------------------------

class AdminInquiryViewSet(viewsets.ModelViewSet):
    """
    /api/v1/admin/inquiries/ — list (?status=&inquiry_type=&search=)
    /api/v1/admin/inquiries/<id>/ — read, PATCH status / admin_notes
    """
    serializer_class = s.AdminInquirySerializer
    permission_classes = [HasCapability("enquiries.manage")]
    http_method_names = ["get", "patch", "head", "options"]
    filterset_fields = ["status", "inquiry_type"]
    search_fields = ["full_name", "email", "organization", "subject"]
    ordering_fields = ["created_at", "status"]
    ordering = ["-created_at"]
    queryset = Inquiry.objects.all()


# ---------------------------------------------------------------------------
# Content (CMS)
# ---------------------------------------------------------------------------

class ContentViewSet(viewsets.ModelViewSet):
    """Full CRUD for one CMS model. Accepts JSON or multipart (image uploads)."""
    permission_classes = [HasCapability("content.manage")]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    pagination_class = None


def content_viewset(model_class, serializer_class, **attrs):
    attrs.update({"queryset": model_class.objects.all(), "serializer_class": serializer_class})
    return type(f"Admin{model_class.__name__}ViewSet", (ContentViewSet,), attrs)


AdminHeroSectionViewSet = content_viewset(HeroSection, s.AdminHeroSectionSerializer)
AdminImpactStatViewSet = content_viewset(ImpactStat, s.AdminImpactStatSerializer)
AdminAboutSectionViewSet = content_viewset(AboutSection, s.AdminAboutSectionSerializer)
AdminTeamMemberViewSet = content_viewset(TeamMember, s.AdminTeamMemberSerializer)
AdminProgramViewSet = content_viewset(Program, s.AdminProgramSerializer)
AdminGalleryImageViewSet = content_viewset(
    GalleryImage, s.AdminGalleryImageSerializer,
    filterset_fields=["program__slug", "category", "is_active"],
    pagination_class=PageNumberPagination,  # galleries grow large
)
AdminEventViewSet = content_viewset(Event, s.AdminEventSerializer, filterset_fields=["status", "is_featured"])
AdminFAQViewSet = content_viewset(FAQ, s.AdminFAQSerializer)
AdminPolicyPageViewSet = content_viewset(PolicyPage, s.AdminPolicyPageSerializer)


# ---------------------------------------------------------------------------
# Users (SuperAdmin)
# ---------------------------------------------------------------------------

class AdminUserListCreateView(generics.ListCreateAPIView):
    """GET/POST /api/v1/admin/users/ — dashboard users (Admin and SuperAdmin)."""
    serializer_class = s.AdminUserSerializer
    permission_classes = [HasCapability("admins.manage")]
    search_fields = ["username", "email", "first_name", "last_name"]
    filterset_fields = ["is_active", "is_superuser"]

    def get_queryset(self):
        return User.objects.filter(Q(is_staff=True) | Q(is_superuser=True)).order_by("-date_joined")


class AdminUserDetailView(generics.RetrieveUpdateAPIView):
    """GET/PUT/PATCH /api/v1/admin/users/<id>/"""
    serializer_class = s.AdminUserSerializer
    permission_classes = [HasCapability("admins.manage")]
    http_method_names = ["get", "put", "patch", "head", "options"]

    def get_queryset(self):
        return User.objects.filter(Q(is_staff=True) | Q(is_superuser=True))

    def perform_update(self, serializer):
        if serializer.instance.pk == self.request.user.pk and serializer.validated_data.get("role") == "admin":
            raise ValidationError({"role": "You cannot remove your own SuperAdmin role."})
        serializer.save()


class AdminUserActiveView(generics.GenericAPIView):
    """
    PATCH /api/v1/admin/users/<id>/deactivate/
    PATCH /api/v1/admin/users/<id>/activate/
    """
    permission_classes = [HasCapability("admins.manage")]
    activate = False

    def get_queryset(self):
        return User.objects.filter(Q(is_staff=True) | Q(is_superuser=True))

    @ACTION_SCHEMA
    def patch(self, request, *args, **kwargs):
        user = self.get_object()
        if user.pk == request.user.pk:
            return Response(
                {"success": False, "message": "You cannot change your own active status."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user.is_active = self.activate
        user.save(update_fields=["is_active"])

        if not self.activate:
            # Kill existing sessions: blacklist all of the user's outstanding refresh tokens
            from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
            for token in OutstandingToken.objects.filter(user=user):
                BlacklistedToken.objects.get_or_create(token=token)

        return Response({
            "success": True,
            "message": f"User {user.username} {'activated' if self.activate else 'deactivated'}.",
        })
