"""
Razorpay API client — implemented with stdlib + requests only.

Replaces the `razorpay` PyPI package which uses `pkg_resources` and is
incompatible with Python 3.14+. All we need are:
  - POST /v1/orders          (create order)
  - HMAC-SHA256 verification (stdlib only)
"""

import hmac
import hashlib
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

RAZORPAY_BASE_URL = "https://api.razorpay.com/v1"


class RazorpayNotConfigured(RuntimeError):
    """The Razorpay keys are not set, so no order can be created."""


def _api_auth() -> tuple[str, str]:
    """Basic Auth pair for the Razorpay API. Never logged or returned to clients."""
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise RazorpayNotConfigured("RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET are not set")
    return settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET


def create_order(
    amount_paise: int,
    currency: str = "INR",
    receipt: str = "",
    notes: dict | None = None,
) -> dict:
    """
    Create a Razorpay order for a one-time payment.

    Args:
        amount_paise: Amount in paise (₹500 = 50000 paise).
        currency: ISO currency code (default INR).
        receipt: Short internal reference string (max 40 chars).
        notes: Up to 15 short key/value pairs shown on the order in the Razorpay dashboard.

    Returns:
        Razorpay order dict with `id`, `amount`, `currency`, etc.

    Raises:
        requests.HTTPError: If the API returns a non-2xx status.
    """
    payload = {
        "amount": amount_paise,
        "currency": currency,
        "receipt": receipt,
        "payment_capture": 1,  # Auto-capture — no manual capture step needed
    }
    if notes:
        payload["notes"] = notes
    auth = _api_auth()

    # One retry on a dropped connection or timeout: a donor's click shouldn't fail on
    # a brief network blip. Razorpay's own errors (4xx/5xx) are not retried here.
    for attempt in (1, 2):
        try:
            response = requests.post(
                f"{RAZORPAY_BASE_URL}/orders",
                json=payload,
                auth=auth,
                timeout=10,
            )
            break
        except (requests.ConnectionError, requests.Timeout) as exc:
            logger.warning("Razorpay order attempt %s could not reach Razorpay: %s", attempt, exc)
            if attempt == 2:
                raise

    if not response.ok:
        # Razorpay explains the problem in error.description; log it (never the keys).
        try:
            detail = response.json().get("error", {}).get("description", "")
        except ValueError:
            detail = response.text[:200]
        logger.error("Razorpay refused the order (HTTP %s): %s", response.status_code, detail)
    response.raise_for_status()
    return response.json()


# ---------------------------------------------------------------------------
# Signature verification — stdlib only, no external deps
# ---------------------------------------------------------------------------

def verify_payment_signature(
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
) -> bool:
    """
    Verify Razorpay payment signature for a one-time payment.
    Message format: order_id + "|" + payment_id

    Fails closed: with no secret configured every signature is rejected, since an
    HMAC keyed with an empty secret is one anyone can compute.
    """
    secret = settings.RAZORPAY_KEY_SECRET
    if not secret:
        logger.error("RAZORPAY_KEY_SECRET is not set; rejecting payment signature")
        return False
    message = f"{razorpay_order_id}|{razorpay_payment_id}"
    expected = hmac.new(
        key=secret.encode("utf-8"),
        msg=message.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, razorpay_signature or "")


def verify_webhook_signature(body: bytes, signature: str) -> bool:
    """
    Verify Razorpay webhook signature.
    Called in the webhook view before processing any event. Fails closed like
    verify_payment_signature: no webhook secret means no webhook is trusted.
    """
    secret = settings.RAZORPAY_WEBHOOK_SECRET
    if not secret:
        logger.error("RAZORPAY_WEBHOOK_SECRET is not set; rejecting webhook")
        return False
    expected = hmac.new(
        key=secret.encode("utf-8"),
        msg=body,
        digestmod=hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature or "")
