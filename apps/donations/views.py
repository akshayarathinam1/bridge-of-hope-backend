"""
Donations views - the core payment flow.

Step 1: POST /create-order/   → Create Razorpay order, return to frontend
Step 2: Frontend opens Razorpay Checkout
Step 3: POST /verify/          → Verify signature, mark paid (client-side confirmation)
Step 4: Razorpay POSTs to /webhooks/razorpay/ (final truth — see webhooks app)
"""

import logging
from django.conf import settings
from django.utils import timezone
from django.db import transaction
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
    DonationSerializer,
)
from .razorpay_client import (
    create_order,
    create_plan,
    create_subscription,
    verify_payment_signature,
    verify_subscription_payment_signature,
)

logger = logging.getLogger(__name__)


class DonationThrottle(AnonRateThrottle):
    """10 requests/minute from the same IP on the donate endpoint."""
    rate = "10/minute"
    scope = "donation"


class CreateOrderView(generics.GenericAPIView):
    """
    POST /api/v1/donations/create-order/

    1. Validate donor info and amount
    2. Create or update Donor record
    3. Create a Donation row (status=CREATED)
    4. Create a Razorpay order (or subscription for monthly)
    5. Return order_id + razorpay_key_id to frontend
    """

    serializer_class = CreateOrderSerializer
    permission_classes = [AllowAny]
    throttle_classes = [DonationThrottle]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        campaign = data["campaign_slug"]  # Already resolved to Campaign object
        amount_paise = data["amount"] * 100  # Convert INR → paise
        frequency = data["frequency"]

        try:
            with transaction.atomic():
                # ─── Get or create Donor ───────────────────────────────────
                donor, created = Donor.objects.get_or_create(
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
                if not created:
                    # Update name/PAN if provided by returning donor
                    update_fields = []
                    if data.get("pan_number") and not donor.pan_number:
                        donor.pan_number = data["pan_number"]
                        update_fields.append("pan_number")
                    if data["full_name"] and donor.full_name != data["full_name"]:
                        donor.full_name = data["full_name"]
                        update_fields.append("full_name")
                    if update_fields:
                        donor.save(update_fields=update_fields)

                receipt = f"boh_{timezone.now().strftime('%Y%m%d%H%M%S')}"

                # ─── One-time payment ──────────────────────────────────────
                if frequency == Donation.Frequency.ONE_TIME:
                    rz_order = create_order(
                        amount_paise=amount_paise,
                        receipt=receipt,
                    )

                    donation = Donation.objects.create(
                        donor=donor,
                        campaign=campaign,
                        amount_paise=amount_paise,
                        frequency=Donation.Frequency.ONE_TIME,
                        status=Donation.Status.CREATED,
                        razorpay_order_id=rz_order["id"],
                        ip_address=self._get_client_ip(request),
                        user_agent=request.META.get("HTTP_USER_AGENT", "")[:500],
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
                            "name": donor.full_name,
                            "email": donor.email,
                            "phone": donor.phone,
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

                    # Create first donation cycle row
                    donation = Donation.objects.create(
                        donor=donor,
                        campaign=campaign,
                        amount_paise=amount_paise,
                        frequency=Donation.Frequency.MONTHLY,
                        status=Donation.Status.CREATED,
                        razorpay_subscription_id=rz_subscription["id"],
                        subscription=subscription,
                        ip_address=self._get_client_ip(request),
                        user_agent=request.META.get("HTTP_USER_AGENT", "")[:500],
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
                            "name": donor.full_name,
                            "email": donor.email,
                            "phone": donor.phone,
                        },
                        "campaign": campaign.name,
                    }, status=status.HTTP_201_CREATED)

        except Exception as exc:
            logger.exception("Failed to create Razorpay order: %s", exc)
            return Response(
                {"success": False, "message": "Payment initiation failed. Please try again."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

    def _get_client_ip(self, request) -> str:
        x_forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
        if x_forwarded:
            return x_forwarded.split(",")[0].strip()
        return request.META.get("REMOTE_ADDR", "")


class VerifyPaymentView(generics.GenericAPIView):
    """
    POST /api/v1/donations/verify/

    Called by the frontend IMMEDIATELY after Razorpay Checkout succeeds.
    This is the fast confirmation path — the webhook is the final source of truth.

    SECURITY: We verify the HMAC signature before marking anything as paid.
    """

    serializer_class = VerifyPaymentSerializer
    permission_classes = [AllowAny]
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
                {"success": False, "message": "Invalid payment signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ─── Mark donation as paid ─────────────────────────────────────────
        try:
            donation = Donation.objects.select_for_update().get(
                razorpay_order_id=data["razorpay_order_id"]
            )
        except Donation.DoesNotExist:
            return Response(
                {"success": False, "message": "Donation record not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if donation.status != Donation.Status.PAID:
            with transaction.atomic():
                donation.status = Donation.Status.PAID
                donation.razorpay_payment_id = data["razorpay_payment_id"]
                donation.razorpay_signature = data["razorpay_signature"]
                donation.paid_at = timezone.now()
                donation.save(update_fields=[
                    "status", "razorpay_payment_id", "razorpay_signature", "paid_at"
                ])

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
                {"success": False, "message": "Invalid subscription payment signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response({
            "success": True,
            "message": "Subscription activated. Your receipt will be emailed shortly.",
        })
