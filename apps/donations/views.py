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
import uuid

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

from django.http import Http404

from .models import Donation
from .serializers import (
    BankReferenceSerializer,
    CreateOrderSerializer,
    VerifyPaymentSerializer,
)
from .razorpay_client import (
    RazorpayNotConfigured,
    create_order,
    verify_payment_signature,
)
from .services import (
    create_bank_transfer_donation,
    get_or_create_donor,
    pending_donation_fields,
)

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


IDEMPOTENCY_PARAM = OpenApiParameter(
    "Idempotency-Key", OpenApiTypes.STR, OpenApiParameter.HEADER,
    description="Optional, 8-64 chars. Generate once per form submission; retries return the same donation.",
)


class IdempotentCreateMixin:
    """
    Idempotency for a create endpoint: send an `Idempotency-Key` header (e.g. a UUID
    generated once per form submission). Retries with the same key and body return the
    original response instead of creating a second donation. Same key + different body → 422.
    Subclasses set `idempotency_scope` and implement `_create(request)`.
    """

    idempotency_scope = ""

    def _idempotent_post(self, request):
        key = request.headers.get("Idempotency-Key")
        if not key:
            return self._create(request)

        if not IDEMPOTENCY_KEY_RE.match(key):
            return Response(
                {"success": False, "message": "Something went wrong with your request. Please refresh the page and try again."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cache_key = f"idem:{self.idempotency_scope}:{key}"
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
            response = self._create(request)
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


class CreateOrderView(IdempotentCreateMixin, generics.GenericAPIView):
    """
    POST /api/v1/donations/create-order/

    1. Validate donor info and amount
    2. Create the Donor record (existing donors are never modified by this public endpoint)
    3. Create a Donation row (status=CREATED) holding a snapshot of the donor details
    4. Create a Razorpay order
    5. Return order_id + razorpay_key_id to frontend

    Idempotent via the `Idempotency-Key` header (see IdempotentCreateMixin).
    """

    serializer_class = CreateOrderSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [DonationThrottle]
    idempotency_scope = "create-order"

    @extend_schema(parameters=[IDEMPOTENCY_PARAM])
    def post(self, request, *args, **kwargs):
        return self._idempotent_post(request)

    def _create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        campaign = data["campaign_slug"]  # Already resolved to Campaign object
        amount_paise = data["amount"] * 100  # Convert INR → paise

        # The donation id is picked now so the Razorpay order can carry it; every
        # payment in the Razorpay dashboard then traces back to its donation.
        donation_id = uuid.uuid4()

        try:
            # Called before the transaction so no database transaction is held
            # open while we wait on Razorpay. An order left unused if the insert
            # below fails is harmless: nobody can pay it without our checkout.
            rz_order = create_order(
                amount_paise=amount_paise,
                receipt=f"boh_{donation_id.hex[:20]}",
                notes={"donation_id": str(donation_id), "campaign": campaign.slug},
            )

            with transaction.atomic():
                donor = get_or_create_donor(data)
                common = pending_donation_fields(
                    data, donor, get_client_ip(request), request.META.get("HTTP_USER_AGENT", "")
                )
                donor_snapshot = common["notes"]["donor"]

                donation = Donation.objects.create(
                    id=donation_id,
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

        except Exception as exc:
            if isinstance(exc, RazorpayNotConfigured):
                logger.error("Cannot take payments: RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET are not set")
            else:
                logger.exception("Failed to create Razorpay order: %s", exc)
            body = {"success": False, "message": "We couldn't start your payment. You haven't been charged. Please try again in a moment."}
            if settings.DEBUG:
                # Local development only: say what went wrong so it shows in the browser's network tab.
                body["debug"] = f"{type(exc).__name__}: {exc}"[:300]
            return Response(body, status=status.HTTP_502_BAD_GATEWAY)


class BankTransferEnabledMixin:
    """The manual bank-transfer endpoints only exist while BANK_TRANSFER_ENABLED is on."""

    def initial(self, request, *args, **kwargs):
        if not getattr(settings, "BANK_TRANSFER_ENABLED", False):
            raise Http404
        super().initial(request, *args, **kwargs)


class BankTransferView(BankTransferEnabledMixin, IdempotentCreateMixin, generics.GenericAPIView):
    """
    POST /api/v1/donations/bank-transfer/

    Temporary launch flow while Razorpay is not live. Records a pending donation
    (status=CREATED, payment_method=bank_transfer) with a reference code the donor
    puts in the transfer remarks. The frontend then shows the bank details; an
    admin marks it paid once the money is seen in the bank statement.
    Same body and idempotency rules as create-order.
    """

    serializer_class = CreateOrderSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [DonationThrottle]
    idempotency_scope = "bank-transfer"

    @extend_schema(parameters=[IDEMPOTENCY_PARAM], responses={201: OpenApiTypes.OBJECT})
    def post(self, request, *args, **kwargs):
        return self._idempotent_post(request)

    def _create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        donation = create_bank_transfer_donation(
            serializer.validated_data,
            ip_address=get_client_ip(request),
            user_agent=request.META.get("HTTP_USER_AGENT", ""),
        )

        from apps.celery_tasks.tasks import send_bank_transfer_notification
        donation_id = str(donation.id)
        transaction.on_commit(lambda: send_bank_transfer_notification.delay(donation_id))

        return Response({
            "success": True,
            "type": "bank_transfer",
            "donation_id": donation_id,
            "reference_code": donation.reference_code,
            "amount_paise": donation.amount_paise,
            "currency": "INR",
            "campaign": donation.campaign.name,
        }, status=status.HTTP_201_CREATED)


class BankReferenceView(BankTransferEnabledMixin, generics.GenericAPIView):
    """
    POST /api/v1/donations/<uuid:pk>/bank-reference/   {"utr": "412345678901"}

    The donor submits the UTR / transaction ID after making the transfer. Allowed
    only while the bank-transfer donation is still pending; it can be corrected
    until an admin confirms it.
    """

    serializer_class = BankReferenceSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [DonationThrottle]

    @extend_schema(responses={200: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
    def post(self, request, pk, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            donation = Donation.objects.select_for_update().filter(pk=pk).first()
            if donation is None or not donation.is_bank_transfer:
                return Response(
                    {"success": False, "message": "We couldn't find this donation."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            if donation.status != Donation.Status.CREATED:
                return Response(
                    {"success": False, "message": "This donation has already been processed. Please contact us if something looks wrong."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            first_submit = not donation.bank_reference
            donation.bank_reference = serializer.validated_data["utr"]
            donation.bank_reference_submitted_at = timezone.now()
            donation.save(update_fields=["bank_reference", "bank_reference_submitted_at", "updated_at"])

        if first_submit:
            from apps.celery_tasks.tasks import send_bank_transfer_notification
            send_bank_transfer_notification.delay(str(donation.id), utr_submitted=True)

        return Response({
            "success": True,
            "message": "Thank you! We'll confirm your transfer and email your 80G receipt within 1-2 working days.",
            "donation_id": str(donation.id),
        })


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
            "payment_method": donation.payment_method or None,
            "reference_code": donation.reference_code if donation.is_bank_transfer else None,
            "bank_reference_submitted": bool(donation.bank_reference),
            "receipt": receipt_data,
        })
