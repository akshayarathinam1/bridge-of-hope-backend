"""Inquiries views."""

import logging
from rest_framework import generics, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from django.conf import settings
from django.core.mail import EmailMessage

from apps.donations.views import get_client_ip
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
        inquiry = serializer.save(ip_address=get_client_ip(self.request) or None)

        # ── Admin notification email ───────────────────────────────────────
        try:
            subject = f"[{inquiry.get_inquiry_type_display()}] {inquiry.subject}"
            body = (
                f"New inquiry from {inquiry.full_name} ({inquiry.email})\n"
                f"Type: {inquiry.get_inquiry_type_display()}\n"
                f"Organization: {inquiry.organization or 'N/A'}\n"
                f"Phone: {inquiry.phone or 'N/A'}\n\n"
                f"Message:\n{inquiry.message}\n\n"
                f"Open in dashboard: {settings.ADMIN_URL}/enquiries?open={inquiry.pk}"
            )
            EmailMessage(
                subject=subject,
                body=body,
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[settings.ADMIN_EMAIL],
            ).send(fail_silently=True)
        except Exception as exc:
            logger.warning("Failed to send inquiry notification: %s", exc)

        # ── Volunteer applicant confirmation email ─────────────────────────
        if inquiry.inquiry_type == Inquiry.InquiryType.VOLUNTEER:
            try:
                # Subject format from frontend: "Volunteer Application – <Area>"
                area_parts = inquiry.subject.split("–")
                area = area_parts[-1].strip() if len(area_parts) > 1 else ""
                area_phrase = (
                    f" — {area} programme"
                    if area and area.lower() not in ("general", "general / any area", "not specified")
                    else ""
                )

                confirm_body = (
                    f"Dear {inquiry.full_name},\n\n"
                    f"Thank you for applying to volunteer with Bridge of Hope Foundation"
                    f"{area_phrase}!\n\n"
                    f"We've received your application and our volunteer coordinator will "
                    f"contact you within 2 working days to discuss next steps.\n\n"
                    f"In the meantime, feel free to explore our programmes:\n"
                    f"{getattr(settings, 'SITE_URL', 'https://bridgeofhope.org.in')}/programs\n\n"
                    f"Warm regards,\n"
                    f"Bridge of Hope Foundation — Volunteer Team\n"
                    f"Email: {settings.DEFAULT_FROM_EMAIL}"
                )
                EmailMessage(
                    subject="We received your volunteer application – Bridge of Hope Foundation",
                    body=confirm_body,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[inquiry.email],
                ).send(fail_silently=True)
            except Exception as exc:
                logger.warning("Failed to send volunteer confirmation email: %s", exc)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        return Response(
            {"success": True, "message": "Thank you! We'll get back to you shortly."},
            status=status.HTTP_201_CREATED,
        )
