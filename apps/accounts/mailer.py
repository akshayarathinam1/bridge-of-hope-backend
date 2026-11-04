"""
Transactional email through the Resend API (https://resend.com/docs/send-with-python).

`send_email` uses the official `resend` SDK when settings.SEND_EMAIL_VIA_RESEND is on (the default
whenever RESEND_API_KEY is set, except in development). Otherwise it hands the message to Django's
EMAIL_BACKEND, so development prints it to the runserver console and tests collect it in
`django.core.mail.outbox`.
"""

import logging

import resend
from django.conf import settings
from django.core.mail import EmailMultiAlternatives

logger = logging.getLogger(__name__)


class EmailSendError(Exception):
    """The email provider refused or could not take the message."""


def send_email(*, to: list[str], subject: str, text: str, html: str | None = None,
               tags: dict[str, str] | None = None) -> str | None:
    """Send one email. Returns the Resend email ID when sent through Resend, else None."""
    from_email = settings.DEFAULT_FROM_EMAIL

    if not settings.SEND_EMAIL_VIA_RESEND:
        message = EmailMultiAlternatives(subject=subject, body=text, from_email=from_email, to=to)
        if html:
            message.attach_alternative(html, "text/html")
        message.send(fail_silently=False)
        return None

    if not settings.RESEND_API_KEY:
        raise EmailSendError("SEND_EMAIL_VIA_RESEND is on but RESEND_API_KEY is not set.")

    resend.api_key = settings.RESEND_API_KEY
    params: resend.Emails.SendParams = {"from": from_email, "to": to, "subject": subject, "text": text}
    if html:
        params["html"] = html
    if tags:
        # Resend tag names and values allow only letters, numbers, underscores and dashes.
        params["tags"] = [{"name": k, "value": v} for k, v in tags.items()]

    try:
        response = resend.Emails.send(params)
    except resend.exceptions.ResendError as exc:
        logger.error("Resend rejected email %r to %s: %s", subject, to, exc)
        raise EmailSendError(str(exc)) from exc
    except Exception as exc:  # network errors from the HTTP client
        logger.exception("Could not reach Resend for email %r to %s", subject, to)
        raise EmailSendError(str(exc)) from exc

    email_id = response.get("id") if isinstance(response, dict) else getattr(response, "id", None)
    logger.info("Sent email %r to %s through Resend (id=%s)", subject, to, email_id)
    return email_id
