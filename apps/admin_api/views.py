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
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models import Count, F, Min, Q, Sum
from django.db.models.functions import TruncMonth
from django_filters.rest_framework import DjangoFilterBackend
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.filters import OrderingFilter
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import HasCapability, has_capability
from apps.accounts.welcome import display_name, send_access_changed_email, send_welcome_email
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

SUCCESSFUL = [Donation.Status.PAID, Donation.Status.PARTIALLY_REFUNDED, Donation.Status.REFUNDED]


def month_start(day: date) -> date:
    return day.replace(day=1)


def add_months(day: date, n: int) -> date:
    """First day of the month n months after day's month (n may be negative)."""
    index = day.year * 12 + day.month - 1 + n
    return date(index // 12, index % 12 + 1, 1)


def financial_year_start(day: date) -> date:
    """1 April of the Indian financial year (April–March) that day falls in."""
    return date(day.year if day.month >= 4 else day.year - 1, 4, 1)


def date_range(request, default_from: date) -> tuple[date, date]:
    """from_date / to_date query params (YYYY-MM-DD); to_date defaults to today. 400 when invalid."""
    params = request.query_params
    try:
        to_date = date.fromisoformat(params.get("to_date") or timezone.localdate().isoformat())
        from_date = date.fromisoformat(params.get("from_date") or default_from.isoformat())
    except ValueError:
        raise ValidationError({"from_date": "Use YYYY-MM-DD dates."})
    if from_date > to_date:
        raise ValidationError({"from_date": "from_date must be on or before to_date."})
    return from_date, to_date


def kpi(qs, date_field, value, this_month: date, aggregate=None):
    """{value, this_month, last_month} for a queryset bucketed by the month of date_field."""
    aggregate = aggregate or Count("pk")
    last_month = add_months(this_month, -1)

    def in_month(start):
        return qs.filter(**{f"{date_field}__date__gte": start, f"{date_field}__date__lt": add_months(start, 1)}) \
                 .aggregate(v=aggregate)["v"] or 0

    return {"value": value, "this_month": in_month(this_month), "last_month": in_month(last_month)}


def inr(paise: int) -> str:
    """50000 → '₹500'; Indian digit grouping is left to the dashboard."""
    rupees = paise / 100
    return f"₹{rupees:,.0f}" if rupees == int(rupees) else f"₹{rupees:,.2f}"


def dashboard_alerts(request) -> list[dict]:
    """Things a Super Admin should act on, most urgent first. Empty when all is well."""
    alerts = []
    week_ago = timezone.now() - timedelta(days=7)
    if has_capability(request.user, "donations.view"):
        failed = Donation.objects.filter(status=Donation.Status.FAILED, created_at__gte=week_ago).count()
        if failed:
            alerts.append({"kind": "payment_failed", "tone": "danger", "href": "/donations",
                           "title": f"{failed} payment{'s' if failed != 1 else ''} failed this week",
                           "body": "Donors may need help finishing their gift. Check the failure reasons under Donations."})
    if has_capability(request.user, "subscriptions.manage"):
        halted = Subscription.objects.filter(status=Subscription.Status.HALTED).count()
        if halted:
            alerts.append({"kind": "subscription_halted", "tone": "danger", "href": "/subscriptions",
                           "title": f"{halted} monthly donation{'s' if halted != 1 else ''} stopped",
                           "body": "Razorpay halted these after repeated failed charges. Ask the donor to update their payment method."})
    if has_capability(request.user, "enquiries.manage"):
        waiting = Inquiry.objects.filter(status=Inquiry.Status.NEW)                                  .exclude(inquiry_type=Inquiry.InquiryType.VOLUNTEER)
        oldest = waiting.order_by("created_at").first()
        if oldest and oldest.created_at < timezone.now() - timedelta(days=2):
            count = waiting.count()
            alerts.append({"kind": "enquiries_waiting", "tone": "pending", "href": "/enquiries",
                           "title": f"{count} contact enquir{'ies' if count != 1 else 'y'} waiting for a reply",
                           "body": f"The oldest arrived {timezone.localtime(oldest.created_at):%d %b}."})
    return alerts


def dashboard_activity(request, limit: int = 8) -> list[dict]:
    """The latest donations, failed payments and enquiries, newest first."""
    items = []
    if has_capability(request.user, "donations.view"):
        for d in Donation.objects.filter(status__in=SUCCESSFUL, paid_at__isnull=False)                                  .select_related("donor", "campaign").order_by("-paid_at")[:limit]:
            name = "Anonymous donor" if d.is_anonymous else d.donor.full_name
            items.append({"kind": "donation", "at": d.paid_at, "href": f"/donations?open={d.pk}",
                          "title": f"{name} donated {inr(d.amount_paise)}",
                          "body": d.campaign.name if d.campaign_id else "General fund"})
        for d in Donation.objects.filter(status=Donation.Status.FAILED).select_related("donor").order_by("-created_at")[:limit]:
            items.append({"kind": "payment_failed", "at": d.created_at, "href": f"/donations?open={d.pk}",
                          "title": f"Payment of {inr(d.amount_paise)} failed",
                          "body": d.failure_reason or "No reason given by Razorpay."})
    if has_capability(request.user, "enquiries.manage"):
        for e in Inquiry.objects.exclude(inquiry_type=Inquiry.InquiryType.VOLUNTEER).order_by("-created_at")[:limit]:
            items.append({"kind": "enquiry", "at": e.created_at, "href": f"/enquiries?open={e.pk}",
                          "title": f"New enquiry from {e.full_name}", "body": e.subject})
    items.sort(key=lambda item: item["at"], reverse=True)
    return items[:limit]


class DashboardStatsView(APIView):
    """GET /api/v1/admin/dashboard/ — KPIs with month-on-month figures, recent donations and enquiries."""
    permission_classes = [HasCapability("overview.totals")]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request, *args, **kwargs):
        paid = Donation.objects.filter(status__in=SUCCESSFUL)
        this_month = month_start(timezone.localdate())
        net = Sum(F("amount_paise") - F("refunded_paise"))

        donations = kpi(paid, "paid_at", (paid.aggregate(v=net)["v"] or 0), this_month, aggregate=net)
        donations = {k: round(v / 100, 2) for k, v in donations.items()}

        # A donor counts in the month of their first successful donation
        first_gifts = Donor.objects.annotate(first_paid=Min("donations__paid_at", filter=Q(donations__status__in=SUCCESSFUL))) \
                                   .filter(first_paid__isnull=False)
        donors = kpi(first_gifts, "first_paid", first_gifts.count(), this_month)

        subs = Subscription.objects.all()
        active = subs.filter(status=Subscription.Status.ACTIVE).count()

        recent = paid.select_related("donor", "campaign", "receipt").order_by("-paid_at", "-created_at")[:5]
        enquiries = Inquiry.objects.order_by("-created_at")[:3]

        return Response({
            "kpis": {
                "donations_inr": donations,
                "donors": donors,
                "successful_transactions": kpi(paid, "paid_at", paid.count(), this_month),
                "active_monthly": kpi(subs, "created_at", active, this_month),
            },
            "alerts": dashboard_alerts(request),
            "activity": dashboard_activity(request),
            "recent_donations": (
                s.AdminDonationListSerializer(recent, many=True).data
                if has_capability(request.user, "donations.view") else []
            ),
            "recent_enquiries": (
                s.AdminInquirySerializer(enquiries, many=True).data
                if has_capability(request.user, "enquiries.manage") else []
            ),
        })


class DashboardTrendView(APIView):
    """
    GET /api/v1/admin/dashboard/trend/?from_date=&to_date=
    One row per calendar month in the range (default: the last 6 months), empty months as zero.
    """
    permission_classes = [HasCapability("overview.totals")]

    @extend_schema(parameters=DATE_FILTERS, responses={200: OpenApiTypes.OBJECT})
    def get(self, request, *args, **kwargs):
        from_date, to_date = date_range(request, default_from=add_months(month_start(timezone.localdate()), -5))

        buckets = {
            row["month"].date() if hasattr(row["month"], "date") else row["month"]: row
            for row in Donation.objects.filter(
                status__in=SUCCESSFUL, paid_at__date__gte=from_date, paid_at__date__lte=to_date,
            ).annotate(month=TruncMonth("paid_at")).values("month")
             .annotate(total_paise=Sum(F("amount_paise") - F("refunded_paise")), count=Count("id"))
        }

        rows, month = [], month_start(from_date)
        while month <= to_date:
            row = buckets.get(month, {})
            rows.append({
                "month": month.strftime("%Y-%m"),
                "label": month.strftime("%b %Y"),
                "total_inr": round((row.get("total_paise") or 0) / 100, 2),
                "count": row.get("count", 0),
            })
            month = add_months(month, 1)
        return Response(rows)


class DashboardOverviewStatsView(APIView):
    """
    GET /api/v1/admin/dashboard/stats/ — the Super Admin overview cards.

    Totals only (no donor names): children helped, active Staff, active donors, and all-time
    net donations with the successful-donation count, each money/count figure with this
    month and last month for comparison.
    """
    permission_classes = [HasCapability("overview.totals")]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request, *args, **kwargs):
        paid = Donation.objects.filter(status__in=SUCCESSFUL)
        this_month = month_start(timezone.localdate())
        net = Sum(F("amount_paise") - F("refunded_paise"))

        donations = kpi(paid, "paid_at", paid.aggregate(v=net)["v"] or 0, this_month, aggregate=net)

        # Children come from the homepage impact counter Staff edit under Site text
        # (e.g. "500+ Children Educated"); there are no per-child records.
        children = ImpactStat.objects.filter(is_active=True, label__icontains="child") \
                                     .order_by("display_order", "pk").first()
        year_ago = timezone.now() - timedelta(days=365)

        return Response({
            "total_children": {"value": children.value, "label": children.label} if children else None,
            "staff_members": User.objects.filter(is_active=True, is_staff=True, is_superuser=False).count(),
            "active_donors": paid.filter(paid_at__gte=year_ago).values("donor").distinct().count(),
            "donations_inr": {k: round(v / 100, 2) for k, v in donations.items()},
            "successful_donations": kpi(paid, "paid_at", paid.count(), this_month),
        })


class DashboardCauseAllocationView(APIView):
    """
    GET /api/v1/admin/dashboard/causes/?from_date=&to_date=
    Net donations per cause (campaign) in the range, default: this financial year (1 April
    to today). Every active campaign is listed, so a cause with nothing yet shows as zero.
    Sorted by net amount, largest first; `share` is the percent of the range's total.
    """
    permission_classes = [HasCapability("overview.totals")]

    @extend_schema(parameters=DATE_FILTERS, responses={200: OpenApiTypes.OBJECT})
    def get(self, request, *args, **kwargs):
        from_date, to_date = date_range(request, default_from=financial_year_start(timezone.localdate()))

        totals = {
            row["campaign"]: row
            for row in Donation.objects.filter(
                status__in=SUCCESSFUL, paid_at__date__gte=from_date, paid_at__date__lte=to_date,
            ).values("campaign").annotate(
                net_paise=Sum(F("amount_paise") - F("refunded_paise")),
                gross_paise=Sum("amount_paise"),
                donations=Count("id"),
                donors=Count("donor", distinct=True),
            )
        }
        campaigns = Campaign.objects.filter(Q(status=Campaign.Status.ACTIVE) | Q(pk__in=totals.keys()))
        total_paise = sum(row["net_paise"] or 0 for row in totals.values())

        causes = []
        for campaign in campaigns:
            row = totals.get(campaign.pk, {})
            net_paise = row.get("net_paise") or 0
            causes.append({
                "slug": campaign.slug,
                "name": campaign.name,
                "donations": row.get("donations", 0),
                "donors": row.get("donors", 0),
                "gross_inr": round((row.get("gross_paise") or 0) / 100, 2),
                "net_inr": round(net_paise / 100, 2),
                "share": round(net_paise * 100 / total_paise, 1) if total_paise else 0,
            })
        causes.sort(key=lambda c: c["net_inr"], reverse=True)

        return Response({
            "from_date": from_date.isoformat(),
            "to_date": to_date.isoformat(),
            "total_inr": round(total_paise / 100, 2),
            "causes": causes,
        })


# ---------------------------------------------------------------------------
# Donations
# ---------------------------------------------------------------------------

def search_donations(qs, term: str):
    """
    Search by donor name/email (never matching a donor who chose to stay anonymous), donation UUID
    or its first 8 characters, and Razorpay order/payment IDs.
    """
    term = (term or "").strip()
    if not term:
        return qs
    visible = Q(is_anonymous=False) & (Q(donor__full_name__icontains=term) | Q(donor__email__icontains=term))
    by_id = Q(razorpay_order_id__icontains=term) | Q(razorpay_payment_id__icontains=term)
    if len(term) >= 8 and all(c in "0123456789abcdef-" for c in term.lower()):
        by_id |= Q(id__istartswith=term)  # Django's UUID lookups ignore dashes on every database
    return qs.filter(visible | by_id)


class AdminDonationListView(generics.ListAPIView):
    """GET /api/v1/admin/donations/ — ?status=&frequency=&campaign__slug=&from_date=&to_date=&search="""
    serializer_class = s.AdminDonationListSerializer
    permission_classes = [HasCapability("donations.view")]
    filter_backends = [DjangoFilterBackend, OrderingFilter]  # search is done by search_donations
    filterset_fields = ["status", "frequency", "campaign__slug"]
    ordering_fields = ["created_at", "paid_at", "amount_paise"]
    ordering = ["-created_at"]

    @extend_schema(parameters=[OpenApiParameter("search", OpenApiTypes.STR), *DATE_FILTERS])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        qs = Donation.objects.select_related("donor", "campaign", "receipt")
        qs = search_donations(qs, self.request.query_params.get("search"))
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
    /api/v1/admin/inquiries/ — list (?status=&inquiry_type=&exclude_inquiry_type=&search=)
    /api/v1/admin/inquiries/<id>/ — read, PATCH status / admin_notes, DELETE
    """
    serializer_class = s.AdminInquirySerializer
    permission_classes = [HasCapability("enquiries.manage")]
    http_method_names = ["get", "patch", "delete", "head", "options"]
    filterset_fields = ["status", "inquiry_type"]
    search_fields = ["full_name", "email", "organization", "subject"]
    ordering_fields = ["created_at", "status"]
    ordering = ["-created_at"]
    queryset = Inquiry.objects.all()

    def get_queryset(self):
        qs = super().get_queryset()
        # Contact messages and volunteer applications share this table; the admin's
        # Contact Enquiries inbox passes ?exclude_inquiry_type=volunteer.
        excluded = self.request.query_params.get("exclude_inquiry_type")
        if excluded:
            qs = qs.exclude(inquiry_type=excluded)
        return qs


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
    """
    GET/POST /api/v1/admin/users/ — dashboard users (Admin and SuperAdmin). Filter with
    ?role=admin|superadmin, ?is_active=true|false, ?search=.

    POST takes {username, email, first_name, last_name, role} and no password, then emails the
    new user their sign-in steps through Resend. The user is created even if that email fails;
    `welcome_email_sent` and `message` say which happened.
    """
    serializer_class = s.AdminUserSerializer
    permission_classes = [HasCapability("admins.manage")]
    search_fields = ["username", "email", "first_name", "last_name"]
    filterset_fields = ["is_active", "is_superuser"]

    def get_queryset(self):
        qs = User.objects.filter(Q(is_staff=True) | Q(is_superuser=True)).order_by("-date_joined")
        role = self.request.query_params.get("role")
        if role in ("admin", "superadmin"):
            qs = qs.filter(is_superuser=role == "superadmin")
        return qs

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        sent = send_welcome_email(user, request.user)
        name = display_name(user)
        message = (
            f"{name} was added. A welcome email with sign-in steps was sent to {user.email}."
            if sent else
            f"{name} was added, but the welcome email couldn't be sent. "
            f"They can sign in at {settings.ADMIN_URL}/login with {user.email}."
        )
        return Response({**serializer.data, "welcome_email_sent": sent, "message": message},
                        status=status.HTTP_201_CREATED)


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
    POST (or PATCH) /api/v1/admin/users/<id>/deactivate/
    POST (or PATCH) /api/v1/admin/users/<id>/activate/

    Body `{"notify": true|false}`, default true: email the user through Resend that their access
    was turned off / back on. Only sent when the status actually changes. The change stands even
    if the email fails; `email_sent` is true, false, or null when no email was asked for.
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
        changed = user.is_active != self.activate
        user.is_active = self.activate
        user.save(update_fields=["is_active"])

        if not self.activate:
            # Kill existing sessions: blacklist all of the user's outstanding refresh tokens
            from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
            for token in OutstandingToken.objects.filter(user=user):
                BlacklistedToken.objects.get_or_create(token=token)

        notify = request.data.get("notify", True)
        if isinstance(notify, str):
            notify = notify.lower() not in ("false", "0", "no", "")
        email_sent = (send_access_changed_email(user, request.user, active=self.activate)
                      if notify and changed else None)

        name = display_name(user)
        message = f"{name} {'activated' if self.activate else 'deactivated'}."
        if email_sent:
            message += f" We emailed {user.email} to let them know."
        elif email_sent is False:
            message += f" The email to {user.email} couldn't be sent, so let them know yourself."
        return Response({"success": True, "message": message, "email_sent": email_sent})

    # The dashboard sends POST; PATCH stays for existing callers.
    post = patch


class AdminUserWelcomeView(generics.GenericAPIView):
    """
    POST /api/v1/admin/users/<id>/resend-welcome/ — email the welcome message with sign-in steps
    again (e.g. the first one went to spam). 400 for deactivated users; 503 if Resend refuses it.
    """
    permission_classes = [HasCapability("admins.manage")]

    def get_queryset(self):
        return User.objects.filter(Q(is_staff=True) | Q(is_superuser=True))

    @ACTION_SCHEMA
    def post(self, request, *args, **kwargs):
        user = self.get_object()
        if not user.is_active:
            return Response({"success": False, "message": "Activate this account before sending sign-in steps."},
                            status=status.HTTP_400_BAD_REQUEST)
        if not send_welcome_email(user, request.user):
            return Response({"success": False, "message": "The email couldn't be sent. Try again in a minute."},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"success": True, "message": f"Sign-in steps sent to {user.email}."})
