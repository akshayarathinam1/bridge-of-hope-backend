"""
Razorpay API client — implemented with stdlib + requests only.

Replaces the `razorpay` PyPI package which uses `pkg_resources` and is
incompatible with Python 3.14+. All we need are:
  - POST /v1/orders          (create order)
  - POST /v1/subscriptions   (create subscription)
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


def create_plan(name: str, amount_paise: int, currency: str = "INR") -> dict:
    """
    Create a Razorpay plan for monthly recurring donations.

    Args:
        name: Plan display name shown to donor.
        amount_paise: Monthly amount in paise.
        currency: ISO currency code (default INR).

    Returns:
        Razorpay plan dict with `id`.

    Raises:
        requests.HTTPError: If the API returns a non-2xx status.
    """
    payload = {
        "period": "monthly",
        "interval": 1,
        "item": {
            "name": name,
            "amount": amount_paise,
            "currency": currency,
        },
    }
    response = requests.post(
        f"{RAZORPAY_BASE_URL}/plans",
        json=payload,
        headers=_auth_header(),
        timeout=10,
    )
    response.raise_for_status()
    return response.json()


def create_subscription(plan_id: str, total_count: int = 120) -> dict:
    """
    Create a Razorpay subscription for monthly recurring donations.

    Args:
        plan_id: Razorpay plan ID (created in the dashboard).
        total_count: Max number of billing cycles (default 120 = 10 years).

    Returns:
        Razorpay subscription dict with `id`, `short_url`, etc.

    Raises:
        requests.HTTPError: If the API returns a non-2xx status.
    """
    payload = {
        "plan_id": plan_id,
        "total_count": total_count,
        "quantity": 1,
    }
    response = requests.post(
        f"{RAZORPAY_BASE_URL}/subscriptions",
        json=payload,
        headers=_auth_header(),
        timeout=10,
    )
    response.raise_for_status()
    return response.json()


def create_refund(payment_id: str, amount_paise: int, reason: str = "") -> dict:
    """
    Refund a captured payment (full or partial).

    The donation row is NOT updated here — the refund is applied once, by
    refund id, through apps.donations.services.apply_refund.
    """
    response = requests.post(
        f"{RAZORPAY_BASE_URL}/payments/{payment_id}/refund",
        json={"amount": amount_paise, "notes": {"reason": reason or "Admin-initiated refund"}},
        headers=_auth_header(),
        timeout=10,
    )
    response.raise_for_status()
    return response.json()


def cancel_subscription(subscription_id: str, cancel_at_cycle_end: bool = False) -> dict:
    """Cancel a Razorpay subscription."""
    response = requests.post(
        f"{RAZORPAY_BASE_URL}/subscriptions/{subscription_id}/cancel",
        json={"cancel_at_cycle_end": 1 if cancel_at_cycle_end else 0},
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


def verify_subscription_payment_signature(
    razorpay_payment_id: str,
    razorpay_subscription_id: str,
    razorpay_signature: str,
) -> bool:
    """
    Verify Razorpay payment signature for a subscription payment.
    Message format: payment_id + "|" + subscription_id
    """
    message = f"{razorpay_payment_id}|{razorpay_subscription_id}"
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
