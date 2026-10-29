"""Custom exception handler for consistent API error responses."""

from rest_framework.views import exception_handler
from rest_framework.response import Response
from rest_framework import status


def custom_exception_handler(exc, context):
    """Return all errors in a consistent envelope: {success, message, errors}."""
    response = exception_handler(exc, context)

    if response is not None:
        data = response.data

        # Flatten detail messages
        if isinstance(data, dict):
            message = data.get("detail", "An error occurred.")
        elif isinstance(data, list):
            message = data[0] if data else "An error occurred."
        else:
            message = str(data)

        response.data = {
            "success": False,
            "message": str(message),
            "errors": data if isinstance(data, dict) else {},
        }

    return response
