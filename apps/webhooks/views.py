"""
Razorpay Webhook Handler — the final source of truth for all payments.

Security:
- Signature verification happens BEFORE any processing
- Each event_id has a UNIQUE constraint; an event is applied at most once
- An event and all of its database effects commit together (one transaction)
- A failed event returns 500 so Razorpay retries it; it is never marked done
- Celery tasks are queued only after the transaction commits
- Campaign totals updated with F() expressions (atomic, no race conditions)

Events handled:
- payment.captured                    → mark donation paid, queue receipt task
- payment.failed                      → mark donation failed
- subscription.charged                → mark/create the cycle donation, queue receipt task
- subscription.activated              → mark subscription active
- subscription.cancelled / halted / completed → update subscription status
- refund.processed                    → record a refund made in the Razorpay dashboard, once per refund id
"""

import json
import logging

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.donations.models import Donation, Subscription, PaymentEvent
from apps.donations.razorpay_client import verify_webhook_signature
from apps.donations.services import add_to_campaign_total, apply_refund

logger = logging.getLogger(__name__)


def _queue_receipt(donation_id) -> None:
    from apps.celery_tasks.tasks import send_donation_receipt
    transaction.on_commit(lambda: send_donation_receipt.delay(str(donation_id)))


@method_decorator(csrf_exempt, name="dispatch")
class RazorpayWebhookView(APIView):
    """
    POST /api/v1/webhooks/razorpay/

    Razorpay sends this on every payment event.
    This endpoint MUST return 200 quickly — Razorpay retries on non-200.
    """

    permission_classes = [AllowAny]
    authentication_classes = []  # No auth — signature-verified instead
    throttle_classes = []        # Never throttle Razorpay

    @extend_schema(
        request=OpenApiTypes.OBJECT,
        responses={200: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT, 500: OpenApiTypes.OBJECT},
        description="Called by Razorpay only. Requires a valid X-Razorpay-Signature header.",
    )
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

        # Razorpay sends the event id in a header; older payloads also carry `id`
        event_id = request.headers.get("X-Razorpay-Event-Id") or payload.get("id", "")
        event_type = payload.get("event", "")

        if not event_id or not event_type:
            return Response({"error": "Missing event id or type"}, status=status.HTTP_400_BAD_REQUEST)

        # ─── 3. Record the event ───────────────────────────────────────────
        try:
            event, _ = PaymentEvent.objects.get_or_create(
                razorpay_event_id=event_id,
                defaults={"event_type": event_type, "payload": payload},
            )
        except IntegrityError:
            # A concurrent delivery of the same event inserted it first
            event = PaymentEvent.objects.get(razorpay_event_id=event_id)

        if event.processed:
            logger.info("Duplicate webhook event %s — skipping", event_id)
            return Response({"status": "already_processed"})

        # ─── 4. Process exactly once ───────────────────────────────────────
        handler = {
            "payment.captured": self._handle_payment_captured,
            "payment.failed": self._handle_payment_failed,
            "subscription.charged": self._handle_subscription_charged,
            "subscription.activated": self._handle_subscription_activated,
            "subscription.cancelled": self._handle_subscription_cancelled,
            "subscription.halted": self._handle_subscription_halted,
            "subscription.completed": self._handle_subscription_completed,
            "refund.processed": self._handle_refund,
        }.get(event_type)

        try:
            with transaction.atomic():
                # Row lock: a concurrent retry of this event waits here, then sees processed=True
                event = PaymentEvent.objects.select_for_update().get(pk=event.pk)
                if event.processed:
                    return Response({"status": "already_processed"})

                if handler:
                    handler(payload)

                event.processed = True
                event.processed_at = timezone.now()
                event.processing_error = ""
                event.save(update_fields=["processed", "processed_at", "processing_error"])

        except Exception as exc:
            logger.exception("Error processing webhook %s: %s", event_id, exc)
            PaymentEvent.objects.filter(pk=event.pk).update(processing_error=str(exc)[:2000])
            # Non-200 so Razorpay retries; the event stays unprocessed until it succeeds
            return Response({"status": "error"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response({"status": "ok"})

    # ------------------------------------------------------------------
    # Handlers — all run inside the event's transaction
    # ------------------------------------------------------------------

    def _handle_payment_captured(self, payload: dict):
        """payment.captured — mark donation paid, update campaign, queue receipt."""
        payment = payload["payload"]["payment"]["entity"]
        razorpay_order_id = payment.get("order_id")
        razorpay_payment_id = payment["id"]

        donation = None
        if razorpay_order_id:
            donation = (
                Donation.objects.select_for_update()
                .filter(razorpay_order_id=razorpay_order_id)
                .first()
            )

        if donation is None:
            # Subscription payments are matched by subscription.charged instead
            logger.info("payment.captured %s has no matching one-time order", razorpay_payment_id)
            return

        if payment.get("amount") != donation.amount_paise or payment.get("currency", "INR") != "INR":
            logger.error(
                "Amount mismatch for donation %s: expected %s INR paise, got %s %s",
                donation.id, donation.amount_paise, payment.get("amount"), payment.get("currency"),
            )
            donation.notes = {**donation.notes, "amount_mismatch": payment.get("amount")}
            donation.save(update_fields=["notes", "updated_at"])
            return

        if donation.status in (Donation.Status.CREATED, Donation.Status.FAILED):
            donation.status = Donation.Status.PAID
            donation.razorpay_payment_id = razorpay_payment_id
            donation.payment_method = payment.get("method") or ""
            donation.failure_reason = ""
            donation.paid_at = donation.paid_at or timezone.now()
            donation.save(update_fields=[
                "status", "razorpay_payment_id", "payment_method", "failure_reason", "paid_at", "updated_at",
            ])

        if donation.status == Donation.Status.PAID:
            add_to_campaign_total(donation)
            _queue_receipt(donation.id)
        logger.info("payment.captured processed for donation %s", donation.id)

    def _handle_payment_failed(self, payload: dict):
        """payment.failed — mark donation as failed."""
        payment = payload["payload"]["payment"]["entity"]
        razorpay_order_id = payment.get("order_id")

        if razorpay_order_id:
            Donation.objects.filter(
                razorpay_order_id=razorpay_order_id,
                status=Donation.Status.CREATED,
            ).update(
                status=Donation.Status.FAILED,
                razorpay_payment_id=payment.get("id"),
                payment_method=payment.get("method") or "",
                failure_reason=(payment.get("error_description") or "")[:500],
                updated_at=timezone.now(),
            )
            logger.info("payment.failed recorded for order %s", razorpay_order_id)

    def _handle_subscription_charged(self, payload: dict):
        """
        subscription.charged — a monthly subscription billing cycle completed.
        The first charge pays the cycle row made at checkout; later charges get a new row.
        """
        payment = payload["payload"]["payment"]["entity"]
        subscription_entity = payload["payload"]["subscription"]["entity"]
        razorpay_subscription_id = subscription_entity["id"]
        razorpay_payment_id = payment["id"]
        amount_paise = payment["amount"]

        subscription = (
            Subscription.objects.select_for_update()
            .filter(razorpay_subscription_id=razorpay_subscription_id)
            .first()
        )
        if subscription is None:
            logger.error("No subscription found: %s", razorpay_subscription_id)
            return

        donation = (
            Donation.objects.select_for_update()
            .filter(razorpay_payment_id=razorpay_payment_id)
            .first()
        )
        if donation is not None and donation.status == Donation.Status.PAID:
            return  # This charge was already recorded

        if donation is None:
            donation = (
                Donation.objects.select_for_update()
                .filter(
                    subscription=subscription,
                    status=Donation.Status.CREATED,
                    razorpay_payment_id__isnull=True,
                )
                .order_by("created_at")
                .first()
            )

        if donation is None:
            first_cycle = subscription.donation_cycles.order_by("created_at").first()
            donation = Donation(
                donor=subscription.donor,
                campaign=subscription.campaign,
                frequency=Donation.Frequency.MONTHLY,
                razorpay_subscription_id=razorpay_subscription_id,
                subscription=subscription,
                notes={"donor": first_cycle.notes.get("donor", {})} if first_cycle else {},
            )

        donation.amount_paise = amount_paise
        donation.status = Donation.Status.PAID
        donation.razorpay_payment_id = razorpay_payment_id
        donation.paid_at = timezone.now()
        donation.save()

        add_to_campaign_total(donation)
        Subscription.objects.filter(pk=subscription.pk).update(
            paid_cycles=F("paid_cycles") + 1,
            status=Subscription.Status.ACTIVE,
            updated_at=timezone.now(),
        )
        _queue_receipt(donation.id)

    def _set_subscription_status(self, payload: dict, new_status: str, **extra):
        sub = payload["payload"]["subscription"]["entity"]
        Subscription.objects.filter(
            razorpay_subscription_id=sub["id"]
        ).update(status=new_status, updated_at=timezone.now(), **extra)

    def _handle_subscription_activated(self, payload: dict):
        sub = payload["payload"]["subscription"]["entity"]
        Subscription.objects.filter(
            razorpay_subscription_id=sub["id"],
            status__in=[Subscription.Status.CREATED, Subscription.Status.AUTHENTICATED],
        ).update(status=Subscription.Status.ACTIVE, updated_at=timezone.now())

    def _handle_subscription_cancelled(self, payload: dict):
        self._set_subscription_status(payload, Subscription.Status.CANCELLED, cancelled_at=timezone.now())

    def _handle_subscription_halted(self, payload: dict):
        self._set_subscription_status(payload, Subscription.Status.HALTED)

    def _handle_subscription_completed(self, payload: dict):
        self._set_subscription_status(payload, Subscription.Status.COMPLETED)

    def _handle_refund(self, payload: dict):
        """
        refund.processed — a refund made in the Razorpay dashboard, applied once per refund id.
        The dashboard never starts refunds itself; this webhook is the only way they reach the donation.
        """
        refund = payload["payload"]["refund"]["entity"]
        donation = Donation.objects.filter(razorpay_payment_id=refund.get("payment_id")).first()
        if donation is None:
            logger.warning("Refund %s for unknown payment %s", refund.get("id"), refund.get("payment_id"))
            return
        apply_refund(donation.pk, refund["id"], refund.get("amount", 0))
