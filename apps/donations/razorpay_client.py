"""
Razorpay API client — implemented with stdlib + requests only.

Replaces the `razorpay` PyPI package which uses `pkg_resources` and is
incompatible with Python 3.14+. All we need are:
  - POST /v1/orders          (create order)
  - HMAC-SHA256 verification (stdlib only)
"""

import hmac
import hashlib
from base64 import b64encode

import requests
from django.conf import settings

RAZORPAY_BASE_URL = "https://api.razorpay.com/v1"


def _auth_header() -> dict:
    """Basic Auth header using Razorpay key_id + key_secret."""
    credentials = f"{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}"
    encoded = b64encode(credentials.encode()).decode()
    return {"Authorization": f"Basic {encoded}"}


def create_order(amount_paise: int, currency: str = "INR", receipt: str = "") -> dict:
    """
    Create a Razorpay order for a one-time payment.

    Args:
        amount_paise: Amount in paise (₹500 = 50000 paise).
        currency: ISO currency code (default INR).
        receipt: Short internal reference string.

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
    response = requests.post(
        f"{RAZORPAY_BASE_URL}/orders",
        json=payload,
        headers=_auth_header(),
        timeout=10,
    )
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
    """
    message = f"{razorpay_order_id}|{razorpay_payment_id}"
    expected = hmac.new(
        key=settings.RAZORPAY_KEY_SECRET.encode("utf-8"),
        msg=message.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, razorpay_signature)


def verify_webhook_signature(body: bytes, signature: str) -> bool:
    """
    Verify Razorpay webhook signature.
    Called in the webhook view before processing any event.
    """
    expected = hmac.new(
        key=settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"),
        msg=body,
        digestmod=hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)
