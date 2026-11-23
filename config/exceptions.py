"""Custom exception handler for consistent API error responses.

Every error is returned as {success, message, errors}. `message` is written for
donors (plain language, says what to do next); `errors` keeps the raw
per-field detail for clients that want it.
"""

from django.conf import settings
from rest_framework.views import exception_handler

GENERIC_MESSAGE = "Something went wrong. Please try again."
CHECK_DETAILS_MESSAGE = "Please check the details you entered and try again."

# Field name -> how a donor would refer to it
FIELD_LABELS = {
    "full_name": "name",
    "email": "email address",
    "phone": "phone number",
    "amount": "donation amount",
    "pan_number": "PAN",
    "pincode": "pincode",
    "campaign_slug": "cause",
    "address_line1": "address",
}

STATUS_MESSAGES = {
    401: "Please sign in to continue.",
    403: "You don't have permission to do that.",
    404: "We couldn't find what you were looking for.",
    405: GENERIC_MESSAGE,
    415: GENERIC_MESSAGE,
    429: "Too many attempts. Please wait a minute and try again.",
}


def _rupees(value: int) -> str:
    return f"₹{value:,}"


def _field_message(field: str, code: str, raw: str) -> str:
    """One donor-friendly sentence for a single field error."""
    label = FIELD_LABELS.get(field, "details")

    if field == "amount":
        if code == "min_value":
            return f"Please enter an amount of at least {_rupees(settings.MIN_DONATION_AMOUNT)}."
        if code == "max_value":
            return f"Online donations are limited to {_rupees(settings.MAX_DONATION_AMOUNT)}. Please enter a smaller amount."
        return "Please enter a valid donation amount."
    if field == "email":
        return "Please enter a valid email address." if code == "invalid" else "Please enter your email address."
    if field == "pan_number":
        return "PAN should look like ABCDE1234F. Please check and try again."
    if field == "campaign_slug":
        return "This cause isn't accepting donations right now. Please choose another."
    if code in ("required", "blank", "null"):
        return f"Please enter your {label}."
    if code == "max_length":
        return f"Your {label} is too long. Please shorten it."
    if code in ("invalid", "invalid_choice"):
        return f"Please enter a valid {label}."
    return CHECK_DETAILS_MESSAGE


def _friendly_message(exc, response) -> str:
    data = response.data
    status_code = response.status_code

    if isinstance(data, dict):
        # Authentication / permission / throttle errors carry a `detail`. A message the
        # code chose on purpose (e.g. "SuperAdmin access required.") is kept; only DRF's
        # stock wording ("Authentication credentials were not provided.") is replaced.
        if "detail" in data:
            detail = str(data["detail"])
            stock = str(getattr(exc, "default_detail", "")) or None
            if detail != stock:
                return detail
            if status_code in STATUS_MESSAGES:
                return STATUS_MESSAGES[status_code]

        for field, errors in data.items():
            if field == "detail":
                continue
            first = errors[0] if isinstance(errors, (list, tuple)) and errors else errors
            code = getattr(first, "code", "") or ""
            if field == "non_field_errors":
                return CHECK_DETAILS_MESSAGE
            return _field_message(field, code, str(first))

    if status_code in STATUS_MESSAGES:
        return STATUS_MESSAGES[status_code]
    if status_code >= 500:
        return "Something went wrong on our side. Please try again shortly."
    if status_code == 400:
        return CHECK_DETAILS_MESSAGE
    return GENERIC_MESSAGE


def custom_exception_handler(exc, context):
    """Return all errors in a consistent envelope: {success, message, errors}."""
    response = exception_handler(exc, context)

    if response is not None:
        data = response.data
        response.data = {
            "success": False,
            "message": _friendly_message(exc, response),
            "errors": data if isinstance(data, dict) else {},
        }

    return response
