"""
Razorpay Webhook Handler — the final source of truth for all payments.

Security:
- Signature verification happens BEFORE any processing
- Each event_id has a UNIQUE constraint (idempotency)
- Campaign totals updated with F() expressions (atomic, no race conditions)

Events handled:
- payment.captured       → mark donation paid, queue receipt task
- payment.failed         → mark donation failed
- subscription.charged   → create new donation cycle, queue receipt task
- subscription.cancelled → mark subscription cancelled
- refund.created         → mark donation refunded
"""

import json
import logging

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.donations.models import Donation, Subscription, PaymentEvent
from apps.donations.razorpay_client import verify_webhook_signature

logger = logging.getLogger(__name__)


@method_decorator(csrf_exempt, name="dispatch")
class RazorpayWebhookView(APIView):
    """
    POST /api/v1/webhooks/razorpay/

    Razorpay sends this on every payment event.
    This endpoint MUST return 200 quickly — Razorpay retries on non-200.
    """

    permission_classes = [AllowAny]
    authentication_classes = []  # No auth — signature-verified instead

    def post(self, request, *args, **kwargs):
        # ─── 1. Signature verification ─────────────────────────────────────
        signature = request.headers.get("X-Razorpay-Signature", "")
        if not signature:
            logger.warning("Webhook received without signature header")
            return Response({"error": "Missing signature"}, status=status.HTTP_400_BAD_REQUEST)

        if not verify_webhook_signature(request.body, signature):
            logger.warning("Webhook signature verification FAILED")
            return Response({"error": "Invalid signature"}, status=status.HTTP_400_BAD_REQUEST)

        # ─── 2. Parse payload ──────────────────────────────────────────────
        try:
            payload = json.loads(request.body)
        except json.JSONDecodeError:
            return Response({"error": "Invalid JSON"}, status=status.HTTP_400_BAD_REQUEST)

        event_id = payload.get("id", "")
        event_type = payload.get("event", "")

        if not event_id or not event_type:
            return Response({"error": "Missing event id or type"}, status=status.HTTP_400_BAD_REQUEST)

        # ─── 3. Idempotency check ──────────────────────────────────────────
        event, created = PaymentEvent.objects.get_or_create(
            razorpay_event_id=event_id,
            defaults={
                "event_type": event_type,
                "payload": payload,
            }
        )

        if not created:
            # Already processed — Razorpay is retrying
            logger.info("Duplicate webhook event %s — skipping", event_id)
            return Response({"status": "already_processed"})

        # ─── 4. Route to handler ───────────────────────────────────────────
        try:
            handler = {
                "payment.captured": self._handle_payment_captured,
                "payment.failed": self._handle_payment_failed,
                "subscription.charged": self._handle_subscription_charged,
                "subscription.cancelled": self._handle_subscription_cancelled,
                "subscription.halted": self._handle_subscription_halted,
                "refund.created": self._handle_refund_created,
            }.get(event_type)

            if handler:
                handler(payload)

            event.processed = True
            event.processed_at = timezone.now()
            event.save(update_fields=["processed", "processed_at"])

        except Exception as exc:
            logger.exception("Error processing webhook %s: %s", event_id, exc)
            event.processing_error = str(exc)
            event.save(update_fields=["processing_error"])
            # Still return 200 so Razorpay doesn't keep retrying a broken event
            return Response({"status": "error_logged"})

        return Response({"status": "ok"})

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    def _handle_payment_captured(self, payload: dict):
        """payment.captured — mark donation paid, update campaign, queue receipt."""
        from apps.celery_tasks.tasks import send_donation_receipt

        payment = payload["payload"]["payment"]["entity"]
        razorpay_order_id = payment.get("order_id")
        razorpay_payment_id = payment["id"]

        if not razorpay_order_id:
            logger.warning("payment.captured has no order_id: %s", razorpay_payment_id)
            return

        try:
            donation = Donation.objects.select_for_update().get(
                razorpay_order_id=razorpay_order_id
            )
        except Donation.DoesNotExist:
            logger.error("No donation found for order_id %s", razorpay_order_id)
            return

        with transaction.atomic():
            if donation.status != Donation.Status.PAID:
                donation.status = Donation.Status.PAID
                donation.razorpay_payment_id = razorpay_payment_id
                donation.paid_at = timezone.now()
                donation.save(update_fields=["status", "razorpay_payment_id", "paid_at"])

            # ── Atomic campaign total update ──────────────────────────────
            if not donation.campaign_total_updated:
                from apps.campaigns.models import Campaign
                Campaign.objects.filter(pk=donation.campaign_id).update(
                    raised_paise=F("raised_paise") + donation.amount_paise,
                    donor_count=F("donor_count") + 1,
                )
                donation.campaign_total_updated = True
                donation.save(update_fields=["campaign_total_updated"])

        # Queue receipt generation (non-blocking)
        send_donation_receipt.delay(str(donation.id))
        logger.info("payment.captured processed for donation %s", donation.id)

    def _handle_payment_failed(self, payload: dict):
        """payment.failed — mark donation as failed."""
        payment = payload["payload"]["payment"]["entity"]
        razorpay_order_id = payment.get("order_id")

        if razorpay_order_id:
            Donation.objects.filter(
                razorpay_order_id=razorpay_order_id,
                status=Donation.Status.CREATED,
            ).update(status=Donation.Status.FAILED, updated_at=timezone.now())
            logger.info("payment.failed recorded for order %s", razorpay_order_id)

    def _handle_subscription_charged(self, payload: dict):
        """
        subscription.charged — a monthly subscription billing cycle completed.
        Creates a new Donation row for this cycle and queues receipt.
        """
        from apps.celery_tasks.tasks import send_donation_receipt

        payment = payload["payload"]["payment"]["entity"]
        subscription_entity = payload["payload"]["subscription"]["entity"]
        razorpay_subscription_id = subscription_entity["id"]
        razorpay_payment_id = payment["id"]
        amount_paise = payment["amount"]

        try:
            subscription = Subscription.objects.select_related("donor", "campaign").get(
                razorpay_subscription_id=razorpay_subscription_id
            )
        except Subscription.DoesNotExist:
            logger.error("No subscription found: %s", razorpay_subscription_id)
            return

        with transaction.atomic():
            # Create a new donation row for this cycle
            donation, created = Donation.objects.get_or_create(
                razorpay_payment_id=razorpay_payment_id,
                defaults={
                    "donor": subscription.donor,
                    "campaign": subscription.campaign,
                    "amount_paise": amount_paise,
                    "frequency": Donation.Frequency.MONTHLY,
                    "status": Donation.Status.PAID,
                    "razorpay_subscription_id": razorpay_subscription_id,
                    "subscription": subscription,
                    "paid_at": timezone.now(),
                    "campaign_total_updated": True,
                }
            )

            if created:
                # Update campaign total
                from apps.campaigns.models import Campaign
                Campaign.objects.filter(pk=subscription.campaign_id).update(
                    raised_paise=F("raised_paise") + amount_paise,
                    donor_count=F("donor_count") + 1,
                )
                # Update subscription cycle count
                Subscription.objects.filter(pk=subscription.pk).update(
                    paid_cycles=F("paid_cycles") + 1,
                    status=Subscription.Status.ACTIVE,
                )
                send_donation_receipt.delay(str(donation.id))

    def _handle_subscription_cancelled(self, payload: dict):
        sub = payload["payload"]["subscription"]["entity"]
        Subscription.objects.filter(
            razorpay_subscription_id=sub["id"]
        ).update(status=Subscription.Status.CANCELLED, cancelled_at=timezone.now())

    def _handle_subscription_halted(self, payload: dict):
        sub = payload["payload"]["subscription"]["entity"]
        Subscription.objects.filter(
            razorpay_subscription_id=sub["id"]
        ).update(status=Subscription.Status.HALTED)

    def _handle_refund_created(self, payload: dict):
        """refund.created — update the donation refund status."""
        refund = payload["payload"]["refund"]["entity"]
        razorpay_payment_id = refund.get("payment_id")
        refund_amount_paise = refund.get("amount", 0)

        try:
            donation = Donation.objects.get(razorpay_payment_id=razorpay_payment_id)
        except Donation.DoesNotExist:
            return

        with transaction.atomic():
            total_refunded = donation.refunded_paise + refund_amount_paise
            if total_refunded >= donation.amount_paise:
                new_status = Donation.Status.REFUNDED
            else:
                new_status = Donation.Status.PARTIALLY_REFUNDED

            donation.refunded_paise = total_refunded
            donation.status = new_status
            donation.save(update_fields=["refunded_paise", "status", "updated_at"])
            logger.info("Refund of ₹%s processed for donation %s", refund_amount_paise // 100, donation.id)
