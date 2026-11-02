"""
Celery background tasks for Bridge of Hope Foundation.

Tasks:
- send_donation_receipt  → Generate PDF, upload to S3, email donor
- send_admin_notification → Notify team of new donation
"""

import io
import logging
from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMessage
from django.utils import timezone
from django.db import transaction

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,  # Retry after 60 seconds
    name="send_donation_receipt",
)
def send_donation_receipt(self, donation_id: str, regenerate: bool = False, resend: bool = False):
    """
    Generate an 80G receipt PDF, store it (S3/R2 in production), and email it to the donor.

    Idempotent: a donation gets exactly one receipt number, the PDF is built once
    and the email is sent once. Retries pick up where the last attempt stopped.

    Args:
        regenerate: rebuild the PDF (e.g. after correcting donor details). Same receipt number.
        resend: email the receipt again even if it was already sent.

    Called by:
    - RazorpayWebhookView._handle_payment_captured
    - RazorpayWebhookView._handle_subscription_charged
    - Admin API: /admin/receipts/<id>/resend/ and /regenerate/
    """
    from django.core.files.base import ContentFile
    from apps.donations.models import Donation
    from apps.receipts.models import Receipt
    from apps.receipts.pdf_generator import generate_receipt_pdf

    try:
        with transaction.atomic():
            # Lock the donation so two concurrent tasks cannot both issue a receipt number
            donation = (
                Donation.objects.select_for_update()
                .select_related("donor", "campaign")
                .filter(id=donation_id, status=Donation.Status.PAID)
                .first()
            )
            if donation is None:
                logger.error("send_donation_receipt: Donation %s not found or not paid", donation_id)
                return

            receipt = Receipt.objects.filter(donation=donation).first()
            if receipt is None:
                receipt = Receipt.create_for_donation(donation)

            if receipt.status == Receipt.Status.CANCELLED:
                logger.info("Receipt %s is cancelled — not sending", receipt.receipt_number)
                return
            if receipt.status == Receipt.Status.SENT and not (resend or regenerate):
                logger.info("Receipt already sent for donation %s", donation_id)
                return

            # ── Generate and store PDF (once, unless regenerating) ───────
            if regenerate or not receipt.pdf_file:
                pdf_bytes = generate_receipt_pdf(receipt)
                filename = f"{receipt.financial_year}_{receipt.receipt_number.replace('/', '_')}.pdf"
                # Uses the configured default storage: private S3/R2 bucket in production,
                # MEDIA_ROOT in development.
                receipt.pdf_file.save(filename, ContentFile(pdf_bytes), save=False)
                if receipt.status == Receipt.Status.PENDING:
                    receipt.status = Receipt.Status.GENERATED
                receipt.save(update_fields=["pdf_file", "status", "updated_at"])
            else:
                with receipt.pdf_file.open("rb") as f:
                    pdf_bytes = f.read()

        # ── Send email ────────────────────────────────────────────────────
        _send_receipt_email(donation, receipt, pdf_bytes)

        first_send = receipt.email_sent_at is None
        receipt.status = Receipt.Status.SENT
        receipt.email_sent_at = timezone.now()
        receipt.save(update_fields=["status", "email_sent_at", "updated_at"])

        logger.info("Receipt %s sent for donation %s", receipt.receipt_number, donation_id)

        # Notify admin team once per donation
        if first_send:
            send_admin_notification.delay(donation_id)

    except Exception as exc:
        logger.exception("send_donation_receipt failed for %s: %s", donation_id, exc)
        raise self.retry(exc=exc)


@shared_task(name="send_admin_notification")
def send_admin_notification(donation_id: str):
    """Send a brief notification email to the admin team for each new donation."""
    from apps.donations.models import Donation

    try:
        donation = Donation.objects.select_related("donor", "campaign").get(id=donation_id)
    except Donation.DoesNotExist:
        return

    subject = f"New Donation ₹{donation.amount_inr:,.0f} — {donation.campaign.name}"
    body = (
        f"A new donation has been received.\n\n"
        f"Donor:     {donation.donor.full_name} ({donation.donor.email})\n"
        f"Campaign:  {donation.campaign.name}\n"
        f"Amount:    ₹{donation.amount_inr:,.0f} ({donation.get_frequency_display()})\n"
        f"Payment ID: {donation.razorpay_payment_id}\n"
        f"Receipt:   {getattr(donation, 'receipt', None) and donation.receipt.receipt_number}\n"
        f"Time:      {donation.paid_at}\n\n"
        f"Admin panel: https://your-backend.onrender.com/bh-admin/donations/donation/"
    )

    email = EmailMessage(
        subject=subject,
        body=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[settings.ADMIN_EMAIL],
    )
    email.send(fail_silently=True)


def _send_receipt_email(donation, receipt, pdf_bytes: bytes):
    """Compose and send the 80G receipt email with PDF attachment."""
    donor = donation.donor
    donor_name = donation.notes.get("donor", {}).get("full_name") or donor.full_name
    amount_inr = donation.amount_inr

    subject = f"Your 80G Donation Receipt — {settings.ORG_NAME}"
    body = f"""Dear {donor_name},

Thank you for your generous donation of ₹{amount_inr:,.0f} to {settings.ORG_NAME}.

Your 80G tax exemption receipt (Receipt No: {receipt.receipt_number}) is attached to this email.
Please retain it for your income tax records.

Donation Details:
  Campaign  : {donation.campaign.name}
  Amount    : ₹{amount_inr:,.0f}
  Date      : {donation.paid_at.strftime('%d %B %Y')}
  Payment ID: {donation.razorpay_payment_id}

This donation qualifies for a 50% deduction under Section 80G of the Income Tax Act, 1961.

With gratitude,
{settings.ORG_NAME} Team
{settings.ORG_EMAIL} | {settings.ORG_PHONE}
"""

    email = EmailMessage(
        subject=subject,
        body=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[receipt.sent_to_email or donor.email],
        reply_to=[settings.ORG_EMAIL],
    )
    email.attach(
        filename=f"80G_Receipt_{receipt.receipt_number.replace('/', '_')}.pdf",
        content=pdf_bytes,
        mimetype="application/pdf",
    )
    email.send()
