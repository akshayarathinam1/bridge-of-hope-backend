"""Receipts views."""

from rest_framework import generics
from rest_framework.permissions import IsAdminUser, AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from django.http import FileResponse, Http404
from django.conf import settings

from .models import Receipt
from .serializers import ReceiptSerializer


class ReceiptDetailView(generics.RetrieveAPIView):
    """
    GET /api/v1/receipts/<receipt_number>/
    Returns receipt metadata. PDF download is a separate endpoint.
    """
    serializer_class = ReceiptSerializer
    permission_classes = [IsAdminUser]
    lookup_field = "receipt_number"
    queryset = Receipt.objects.select_related("donation__donor", "donation__campaign")


class ReceiptDownloadView(APIView):
    """
    GET /api/v1/receipts/<receipt_number>/download/
    Returns the signed S3 URL or streams the file for download.
    """
    permission_classes = [AllowAny]  # Secured by unguessable receipt numbers

    def get(self, request, receipt_number, *args, **kwargs):
        try:
            receipt = Receipt.objects.get(receipt_number=receipt_number)
        except Receipt.DoesNotExist:
            raise Http404

        if not receipt.pdf_file:
            return Response({"error": "Receipt PDF not yet generated."}, status=202)

        if not settings.DEBUG:
            # Production: return a signed URL
            url = receipt.pdf_file.url  # django-storages generates signed URL
            return Response({"url": url})
        else:
            # Development: stream the file
            try:
                return FileResponse(
                    open(receipt.pdf_file.path, "rb"),
                    content_type="application/pdf",
                    as_attachment=True,
                    filename=f"Receipt_{receipt_number.replace('/', '_')}.pdf",
                )
            except FileNotFoundError:
                raise Http404
