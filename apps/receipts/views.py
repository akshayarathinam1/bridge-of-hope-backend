"""Receipts views."""

from django.http import Http404, HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Receipt


def receipt_html_response(receipt: Receipt):
    """The 80G receipt as a printable web page, rendered on demand (nothing is stored)."""
    from django.template.loader import render_to_string

    from .utils import build_receipt_context

    html = render_to_string("receipts/80g_receipt_email.html", build_receipt_context(receipt))
    return HttpResponse(html, content_type="text/html; charset=utf-8")


class ReceiptDownloadView(APIView):
    """
    GET /api/v1/receipts/download/<access_token>/

    Public download link for a donor's 80G receipt. The token is a random
    secret (not the sequential receipt number), shared only with the donor
    via the thank-you page. Admins download through /api/v1/admin/receipts/.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses={(200, "text/html"): OpenApiTypes.STR},
                   description="The receipt as a printable HTML page.")
    def get(self, request, access_token, *args, **kwargs):
        receipt = Receipt.objects.filter(access_token=access_token).first()
        if receipt is None:
            raise Http404
        return receipt_html_response(receipt)
