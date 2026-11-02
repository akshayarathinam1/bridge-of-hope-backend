"""Receipts views."""

from django.conf import settings
from django.http import FileResponse, Http404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Receipt


def receipt_file_response(receipt: Receipt):
    """Return the PDF: a short-lived signed URL in production, the file itself in development."""
    if not receipt.pdf_file:
        return Response(
            {"success": False, "message": "Receipt PDF not yet generated."}, status=202
        )

    if not settings.DEBUG:
        # Production: private bucket — django-storages returns a signed, expiring URL
        return Response({"success": True, "url": receipt.pdf_file.url})

    try:
        return FileResponse(
            receipt.pdf_file.open("rb"),
            content_type="application/pdf",
            as_attachment=True,
            filename=f"Receipt_{receipt.receipt_number.replace('/', '_')}.pdf",
        )
    except FileNotFoundError:
        raise Http404


class ReceiptDownloadView(APIView):
    """
    GET /api/v1/receipts/download/<access_token>/

    Public download link for a donor's 80G receipt. The token is a random
    secret (not the sequential receipt number), shared only with the donor
    via the thank-you page. Admins download through /api/v1/admin/receipts/.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses={
        (200, "application/pdf"): OpenApiTypes.BINARY,
        202: OpenApiTypes.OBJECT,
    }, description="PDF in development; JSON with a signed `url` in production; 202 if not generated yet.")
    def get(self, request, access_token, *args, **kwargs):
        receipt = Receipt.objects.filter(access_token=access_token).first()
        if receipt is None:
            raise Http404
        return receipt_file_response(receipt)
