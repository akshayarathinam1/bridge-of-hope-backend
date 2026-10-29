"""Inquiries views."""

import logging
from rest_framework import generics, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from django.conf import settings
from django.core.mail import EmailMessage

from .models import Inquiry
from .serializers import InquiryCreateSerializer

logger = logging.getLogger(__name__)


class ContactThrottle(AnonRateThrottle):
    """5 submissions/minute per IP."""
    rate = "5/minute"
    scope = "contact"


class InquiryCreateView(generics.CreateAPIView):
    """
    POST /api/v1/inquiries/
    Public endpoint for contact form and CSR inquiry submissions.
    """

    serializer_class = InquiryCreateSerializer
    permission_classes = [AllowAny]
    authentication_classes = []   # Public — no JWT needed
    throttle_classes = [ContactThrottle]

    def perform_create(self, serializer):
        x_forwarded = self.request.META.get("HTTP_X_FORWARDED_FOR")
        ip = x_forwarded.split(",")[0].strip() if x_forwarded else self.request.META.get("REMOTE_ADDR", "")

        inquiry = serializer.save(ip_address=ip)

        # Email notification to admin
        try:
            subject = f"[{inquiry.get_inquiry_type_display()}] {inquiry.subject}"
            body = (
                f"New inquiry from {inquiry.full_name} ({inquiry.email})\n"
                f"Type: {inquiry.get_inquiry_type_display()}\n"
                f"Organization: {inquiry.organization or 'N/A'}\n"
                f"Phone: {inquiry.phone or 'N/A'}\n\n"
                f"Message:\n{inquiry.message}\n\n"
                f"Admin: https://your-backend.onrender.com/bh-admin/inquiries/inquiry/{inquiry.pk}/change/"
            )
            EmailMessage(
                subject=subject,
                body=body,
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[settings.ADMIN_EMAIL],
            ).send(fail_silently=True)
        except Exception as exc:
            logger.warning("Failed to send inquiry notification: %s", exc)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        return Response(
            {"success": True, "message": "Thank you! We'll get back to you shortly."},
            status=status.HTTP_201_CREATED,
        )
