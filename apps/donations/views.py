"""
Donations views - the core payment flow.

Step 1: POST /create-order/   → Create Razorpay order, return to frontend
Step 2: Frontend opens Razorpay Checkout
Step 3: POST /verify/          → Verify signature, mark paid (client-side confirmation)
Step 4: Razorpay POSTs to /webhooks/razorpay/ (final truth — see webhooks app)
Step 5: GET /<donation_id>/status/ → Thank-you page polls payment + receipt status
"""

import hashlib
import json
import logging
import re

from django.conf import settings
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from django.db import transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from apps.donors.models import Donor
from .models import Donation, Subscription
from .serializers import (
    CreateOrderSerializer,
    VerifyPaymentSerializer,
    VerifySubscriptionSerializer,
)
from .razorpay_client import (
    create_order,
    create_plan,
    create_subscription,
    verify_payment_signature,
    verify_subscription_payment_signature,
)
from .services import build_donor_snapshot

logger = logging.getLogger(__name__)

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")
IDEMPOTENCY_TTL = 24 * 60 * 60   # Replay window for a finished request
IDEMPOTENCY_LOCK_TTL = 60        # How long an in-flight request holds the key


class DonationThrottle(AnonRateThrottle):
    """10 requests/minute from the same IP on the donate endpoint."""
    rate = "10/minute"
    scope = "donation"


def get_client_ip(request) -> str:
    """
    Client IP for audit logs. Behind NUM_PROXIES trusted proxies the real client
    is that many entries from the right of X-Forwarded-For; the left-most entry
    is whatever the client chose to send.
    """
    x_forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    num_proxies = settings.REST_FRAMEWORK.get("NUM_PROXIES")
    if x_forwarded and num_proxies:
        entries = [e.strip() for e in x_forwarded.split(",")]
        return entries[-min(num_proxies, len(entries))]
    return request.META.get("REMOTE_ADDR", "")


class CreateOrderView(generics.GenericAPIView):
    """
    POST /api/v1/donations/create-order/

    1. Validate donor info and amount
    2. Create the Donor record (existing donors are never modified by this public endpoint)
    3. Create a Donation row (status=CREATED) holding a snapshot of the donor details
    4. Create a Razorpay order (or subscription for monthly)
    5. Return order_id + razorpay_key_id to frontend

    Idempotency: send an `Idempotency-Key` header (e.g. a UUID generated once per
    form submission). Retries with the same key and body return the original
    response instead of creating a second order. Same key + different body → 422.
    """

    serializer_class = CreateOrderSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [DonationThrottle]

    @extend_schema(parameters=[OpenApiParameter(
        "Idempotency-Key", OpenApiTypes.STR, OpenApiParameter.HEADER,
        description="Optional, 8-64 chars. Generate once per form submission; retries return the same order.",
    )])
    def post(self, request, *args, **kwargs):
        key = request.headers.get("Idempotency-Key")
        if not key:
            return self._create_order(request)

        if not IDEMPOTENCY_KEY_RE.match(key):
            return Response(
                {"success": False, "message": "Something went wrong with your request. Please refresh the page and try again."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cache_key = f"idem:create-order:{key}"
        fingerprint = hashlib.sha256(
            json.dumps(request.data, sort_keys=True, default=str).encode()
        ).hexdigest()

        if not cache.add(cache_key, {"fp": fingerprint, "state": "pending"}, IDEMPOTENCY_LOCK_TTL):
            cached = cache.get(cache_key) or {}
            if cached.get("fp") != fingerprint:
                return Response(
                    {"success": False, "message": "Something went wrong with your request. Please refresh the page and try again."},
                    status=status.HTTP_422_UNPROCESSABLE_ENTITY,
                )
            if cached.get("state") == "pending":
                return Response(
                    {"success": False, "message": "Your donation is already being processed. Please wait a moment."},
                    status=status.HTTP_409_CONFLICT,
                )
            response = Response(cached["body"], status=cached["status"])
            response["Idempotent-Replayed"] = "true"
            return response

        try:
            response = self._create_order(request)
        except Exception:
            cache.delete(cache_key)
            raise

        if response.status_code >= 500:
            # Let the donor retry a gateway failure with the same key
            cache.delete(cache_key)
        else:
            cache.set(
                cache_key,
                {"fp": fingerprint, "state": "done", "body": response.data, "status": response.status_code},
                IDEMPOTENCY_TTL,
            )
        return response

    def _create_order(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        campaign = data["campaign_slug"]  # Already resolved to Campaign object
        amount_paise = data["amount"] * 100  # Convert INR → paise
        frequency = data["frequency"]
        donor_snapshot = build_donor_snapshot(data)

        try:
            with transaction.atomic():
                # ─── Get or create Donor ───────────────────────────────────
                # An existing donor is matched by email but never updated here:
                # anyone can type any email, so this endpoint must not change
                # another person's stored name, PAN or address.
                donor, _ = Donor.objects.get_or_create(
                    email=data["email"],
                    defaults={
                        "full_name": data["full_name"],
                        "phone": data.get("phone", ""),
                        "address_line1": data.get("address_line1", ""),
                        "address_line2": data.get("address_line2", ""),
                        "city": data.get("city", ""),
                        "state": data.get("state", ""),
                        "pincode": data.get("pincode", ""),
                        "pan_number": data.get("pan_number", ""),
                        "wants_updates": data.get("wants_updates", True),
                        "consent_given_at": timezone.now(),
                    }
                )

                receipt = f"boh_{timezone.now().strftime('%Y%m%d%H%M%S')}"
                common = {
                    "donor": donor,
                    "campaign": campaign,
                    "amount_paise": amount_paise,
                    "status": Donation.Status.CREATED,
                    "is_anonymous": data.get("is_anonymous", False),
                    "notes": {"donor": donor_snapshot},
                    "ip_address": get_client_ip(request) or None,
                    "user_agent": request.META.get("HTTP_USER_AGENT", "")[:500],
                }

                # ─── One-time payment ──────────────────────────────────────
                if frequency == Donation.Frequency.ONE_TIME:
                    rz_order = create_order(
                        amount_paise=amount_paise,
                        receipt=receipt,
                    )

                    donation = Donation.objects.create(
                        frequency=Donation.Frequency.ONE_TIME,
                        razorpay_order_id=rz_order["id"],
                        **common,
                    )

                    return Response({
                        "success": True,
                        "type": "one_time",
                        "donation_id": str(donation.id),
                        "razorpay_order_id": rz_order["id"],
                        "razorpay_key_id": settings.RAZORPAY_KEY_ID,
                        "amount_paise": amount_paise,
                        "currency": "INR",
                        "donor": {
                            "name": donor_snapshot["full_name"],
                            "email": donor_snapshot["email"],
                            "phone": donor_snapshot["phone"],
                        },
                        "campaign": campaign.name,
                    }, status=status.HTTP_201_CREATED)

                # ─── Monthly subscription ──────────────────────────────────
                else:
                    # Create a Razorpay plan then subscription
                    rz_plan = create_plan(
                        name=f"Monthly donation - {campaign.name}",
                        amount_paise=amount_paise,
                    )

                    rz_subscription = create_subscription(
                        plan_id=rz_plan["id"],
                    )

                    subscription = Subscription.objects.create(
                        donor=donor,
                        campaign=campaign,
                        amount_paise=amount_paise,
                        razorpay_subscription_id=rz_subscription["id"],
                        razorpay_plan_id=rz_plan["id"],
                        status=Subscription.Status.CREATED,
                    )

                    # First donation cycle row — marked paid by subscription.charged
                    donation = Donation.objects.create(
                        frequency=Donation.Frequency.MONTHLY,
                        razorpay_subscription_id=rz_subscription["id"],
                        subscription=subscription,
                        **common,
                    )

                    return Response({
                        "success": True,
                        "type": "subscription",
                        "donation_id": str(donation.id),
                        "razorpay_subscription_id": rz_subscription["id"],
                        "razorpay_key_id": settings.RAZORPAY_KEY_ID,
                        "amount_paise": amount_paise,
                        "currency": "INR",
                        "donor": {
                            "name": donor_snapshot["full_name"],
                            "email": donor_snapshot["email"],
                            "phone": donor_snapshot["phone"],
                        },
                        "campaign": campaign.name,
                    }, status=status.HTTP_201_CREATED)

        except Exception as exc:
            logger.exception("Failed to create Razorpay order: %s", exc)
            return Response(
                {"success": False, "message": "We couldn't start your payment. You haven't been charged. Please try again in a moment."},
                status=status.HTTP_502_BAD_GATEWAY,
            )


class VerifyPaymentView(generics.GenericAPIView):
    """
    POST /api/v1/donations/verify/

    Called by the frontend IMMEDIATELY after Razorpay Checkout succeeds.
    This is the fast confirmation path — the webhook is the final source of truth.

    SECURITY: We verify the HMAC signature before marking anything as paid.
    Idempotent: calling it again for the same order returns the same result.
    """

    serializer_class = VerifyPaymentSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [DonationThrottle]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # ─── Signature verification ────────────────────────────────────────
        is_valid = verify_payment_signature(
            razorpay_order_id=data["razorpay_order_id"],
            razorpay_payment_id=data["razorpay_payment_id"],
            razorpay_signature=data["razorpay_signature"],
        )

        if not is_valid:
            logger.warning(
                "Invalid payment signature for order %s | payment %s",
                data["razorpay_order_id"], data["razorpay_payment_id"]
            )
            return Response(
                {"success": False, "message": "We couldn't confirm your payment. If money was deducted from your account, it will be refunded automatically, or please contact us with your payment details."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ─── Mark donation as paid ─────────────────────────────────────────
        with transaction.atomic():
            donation = (
                Donation.objects.select_for_update()
                .filter(razorpay_order_id=data["razorpay_order_id"])
                .first()
            )
            if donation is None:
                return Response(
                    {"success": False, "message": "We couldn't find this donation. If you were charged, please contact us and we'll sort it out."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            # Only a pending (or previously failed) attempt moves to PAID; a
            # refunded donation is never flipped back.
            if donation.status in (Donation.Status.CREATED, Donation.Status.FAILED):
                donation.status = Donation.Status.PAID
                donation.razorpay_payment_id = data["razorpay_payment_id"]
                donation.razorpay_signature = data["razorpay_signature"]
                donation.paid_at = timezone.now()
                donation.save(update_fields=[
                    "status", "razorpay_payment_id", "razorpay_signature", "paid_at", "updated_at"
                ])

                # Fast path: email the receipt now instead of waiting for the webhook.
                # The task is idempotent, so the webhook queuing it again is harmless.
                from apps.celery_tasks.tasks import send_donation_receipt
                donation_id = str(donation.id)
                transaction.on_commit(lambda: send_donation_receipt.delay(donation_id))

        # The Celery task for receipt + campaign total is handled in the webhook handler.
        # This endpoint only gives the donor fast visual feedback.
        return Response({
            "success": True,
            "message": "Payment verified. Your receipt will be emailed shortly.",
            "donation_id": str(donation.id),
        })


class VerifySubscriptionView(generics.GenericAPIView):
    """
    POST /api/v1/donations/verify-subscription/
    Verify the first payment of a monthly subscription.
    """

    serializer_class = VerifySubscriptionSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [DonationThrottle]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        is_valid = verify_subscription_payment_signature(
            razorpay_payment_id=data["razorpay_payment_id"],
            razorpay_subscription_id=data["razorpay_subscription_id"],
            razorpay_signature=data["razorpay_signature"],
        )

        if not is_valid:
            return Response(
                {"success": False, "message": "We couldn't confirm your monthly donation. If money was deducted from your account, please contact us and we'll sort it out."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        subscription = Subscription.objects.filter(
            razorpay_subscription_id=data["razorpay_subscription_id"]
        ).first()
        if subscription is None:
            return Response(
                {"success": False, "message": "We couldn't find this monthly donation. If you were charged, please contact us and we'll sort it out."},
                status=status.HTTP_404_NOT_FOUND,
            )

        Subscription.objects.filter(
            pk=subscription.pk, status=Subscription.Status.CREATED
        ).update(status=Subscription.Status.AUTHENTICATED, updated_at=timezone.now())

        first_cycle = subscription.donation_cycles.order_by("created_at").first()

        return Response({
            "success": True,
            "message": "Subscription activated. Your receipt will be emailed shortly.",
            "donation_id": str(first_cycle.id) if first_cycle else None,
        })


class DonationStatusView(generics.GenericAPIView):
    """
    GET /api/v1/donations/<uuid:pk>/status/

    Used by the /donate/thank-you page to show payment and receipt status.
    The donation id is a random UUID returned only to the donor's browser,
    so no donor contact details or PAN are included in the response.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
    def get(self, request, pk, *args, **kwargs):
        donation = (
            Donation.objects.select_related("campaign", "receipt")
            .filter(pk=pk)
            .first()
        )
        if donation is None:
            return Response(
                {"success": False, "message": "We couldn't find this donation. Please check your email for confirmation."},
                status=status.HTTP_404_NOT_FOUND,
            )

        receipt = getattr(donation, "receipt", None)
        receipt_data = {"status": "pending", "receipt_number": None, "download_url": None}
        if receipt is not None:
            receipt_data = {
                "status": receipt.status,
                "receipt_number": receipt.receipt_number,
                "download_url": (
                    request.build_absolute_uri(
                        reverse("receipts:receipt-download", args=[receipt.access_token])
                    )
                    if receipt.status in ("generated", "sent") else None
                ),
            }

        donor_name = donation.notes.get("donor", {}).get("full_name", "")

        return Response({
            "success": True,
            "donation_id": str(donation.id),
            "status": donation.status,
            "frequency": donation.frequency,
            "amount_inr": donation.amount_inr,
            "campaign": donation.campaign.name,
            "donor_first_name": donor_name.split(" ")[0] if donor_name else "",
            "paid_at": donation.paid_at,
            "receipt": receipt_data,
        })
