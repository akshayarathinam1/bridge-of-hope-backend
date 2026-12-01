"""
Celery background tasks for Bridge of Hope Foundation.

Tasks:
- send_donation_receipt  → Email the donor their 80G receipt (HTML email)
- send_admin_notification → Notify team of new donation
"""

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
    default_retry_delay=20,  # Retry after 20 seconds
    name="send_donation_receipt",
)
def send_donation_receipt(self, donation_id: str, regenerate: bool = False, resend: bool = False):
    """
    Email the donor their 80G receipt (HTML email, no PDF).

    Idempotent: a donation gets exactly one receipt number and one email, even when the
    verify endpoint and the Razorpay webhook both queue this task at the same time (the
    donation row lock serialises them and the second one sees the receipt as SENT).

    Args:
        regenerate: kept for the admin API; same as `resend` now that there is no PDF to rebuild.
        resend: email the receipt again even if it was already sent.

    Called by:
    - VerifyPaymentView (fast path) and RazorpayWebhookView (final truth)
    - Admin API: /admin/receipts/<id>/resend/ and /regenerate/
    """
    from apps.donations.models import Donation
    from apps.receipts.models import Receipt

    try:
        with transaction.atomic():
            # Lock the donation so two concurrent tasks cannot both issue a number or send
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
                logger.info("Receipt %s is cancelled - not sending", receipt.receipt_number)
                return
            if receipt.status == Receipt.Status.SENT and not (resend or regenerate):
                logger.info("Receipt already sent for donation %s", donation_id)
                return

            _send_receipt_email(donation, receipt)

            first_send = receipt.email_sent_at is None
            receipt.status = Receipt.Status.SENT
            receipt.email_sent_at = timezone.now()
            receipt.save(update_fields=["status", "email_sent_at", "updated_at"])

        logger.info("Receipt %s emailed for donation %s", receipt.receipt_number, donation_id)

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
        f"Payment ID: {donation.payment_reference}\n"
        f"Receipt:   {getattr(donation, 'receipt', None) and donation.receipt.receipt_number}\n"
        f"Time:      {donation.paid_at}\n\n"
        f"Open in dashboard: {settings.ADMIN_URL}/donations?open={donation.id}"
    )

    email = EmailMessage(
        subject=subject,
        body=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[settings.ADMIN_EMAIL],
    )
    email.send(fail_silently=True)


@shared_task(name="send_bank_transfer_notification")
def send_bank_transfer_notification(donation_id: str, utr_submitted: bool = False):
    """
    Tell the admin team about a pending bank-transfer donation (new pledge, or the
    donor has just submitted their UTR) so they can match it in the bank statement.
    """
    from apps.donations.models import Donation

    try:
        donation = Donation.objects.select_related("donor", "campaign").get(id=donation_id)
    except Donation.DoesNotExist:
        return

    snapshot = donation.notes.get("donor", {})
    name = snapshot.get("full_name") or donation.donor.full_name
    email_addr = snapshot.get("email") or donation.donor.email
    phone = snapshot.get("phone") or donation.donor.phone
    what = "UTR submitted" if utr_submitted else "New bank-transfer pledge"

    subject = f"{what}: ₹{donation.amount_inr:,.0f} — {name} [{donation.reference_code}]"
    body = (
        f"{what}. Please check the bank statement and confirm it in the dashboard.\n\n"
        f"Donor:      {name} ({email_addr}{', ' + phone if phone else ''})\n"
        f"Campaign:   {donation.campaign.name}\n"
        f"Amount:     ₹{donation.amount_inr:,.0f}\n"
        f"Reference:  {donation.reference_code}  (donor was asked to put this in the transfer remarks)\n"
        f"UTR:        {donation.bank_reference or 'not submitted yet'}\n"
        f"Created:    {donation.created_at}\n\n"
        f"Open in dashboard: {settings.ADMIN_URL}/donations?open={donation.id}"
    )

    EmailMessage(
        subject=subject,
        body=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[settings.ADMIN_EMAIL],
    ).send(fail_silently=True)


def _send_receipt_email(donation, receipt) -> None:
    """Email the 80G receipt as an HTML message (plain-text fallback included)."""
    from django.template.loader import render_to_string
    from apps.accounts.mailer import send_email
    from apps.receipts.utils import build_receipt_context

    context = build_receipt_context(receipt)
    donor_name = context["donor_name"] or donation.donor.full_name
    amount_inr = donation.amount_inr

    text = f"""Dear {donor_name},

Thank you for your generous donation of ₹{amount_inr:,.0f} to {settings.ORG_NAME}.

Your 80G tax receipt
  Receipt No : {receipt.receipt_number}
  Campaign   : {donation.campaign.name}
  Amount     : ₹{amount_inr:,.0f} ({context["amount_words"]})
  Date       : {donation.paid_at.strftime('%d %B %Y')}
  Payment ID : {donation.payment_reference}

This donation qualifies for a 50% deduction under Section 80G of the Income Tax Act, 1961.
Please keep this email for your income tax records.

With gratitude,
{settings.ORG_NAME} Team
{settings.ORG_EMAIL}
"""

    send_email(
        to=[receipt.sent_to_email or donation.donor.email],
        subject=f"Your 80G Donation Receipt {receipt.receipt_number} - {settings.ORG_NAME}",
        text=text,
        html=render_to_string("receipts/80g_receipt_email.html", context),
        tags={"type": "receipt"},
    )
