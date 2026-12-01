"""Accounts views — emailed-code dashboard sign-in, profile, logout."""

from django.contrib.auth.models import update_last_login
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from . import otp
from .serializers import (
    LogoutSerializer,
    OtpRequestSerializer,
    OtpResendSerializer,
    OtpVerifySerializer,
    UserProfileSerializer,
    UserProfileUpdateSerializer,
)


class LoginThrottle(AnonRateThrottle):
    """Per-IP limit on top of django-axes' per-username lockout."""
    rate = "10/minute"
    scope = "login"


class OtpRequestView(generics.GenericAPIView):
    """
    POST /api/v1/auth/otp/request/ {email}
    Emails a 6-digit code to a dashboard user and returns {mfa_required, mfa_token, email_hint}.
    The response is the same whether or not the email has an account.
    """
    serializer_class = OtpRequestSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [LoginThrottle]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token, hint = otp.start_challenge(serializer.validated_data["email"])
        except otp.OtpDeliveryError as exc:
            return Response({"success": False, "message": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"mfa_required": True, "mfa_token": token, "email_hint": hint})


class OtpVerifyView(generics.GenericAPIView):
    """POST /api/v1/auth/2fa/verify/ {mfa_token, code} → {access, refresh, user}."""
    serializer_class = OtpVerifySerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [LoginThrottle]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = otp.verify(serializer.validated_data["mfa_token"], serializer.validated_data["code"])
        except otp.OtpError as exc:
            return Response({"success": False, "message": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        refresh = RefreshToken.for_user(user)
        update_last_login(None, user)
        return Response({
            "access": str(refresh.access_token),
            "refresh": str(refresh),
            "user": UserProfileSerializer(user).data,
        })


class OtpResendView(generics.GenericAPIView):
    """POST /api/v1/auth/2fa/resend/ {mfa_token} → {success}; at most once every 30 seconds."""
    serializer_class = OtpResendSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [LoginThrottle]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            otp.resend(serializer.validated_data["mfa_token"])
        except otp.OtpDeliveryError as exc:
            return Response({"success": False, "message": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except otp.OtpError as exc:
            return Response({"success": False, "message": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"success": True, "message": "We sent a new code."})


class UserProfileView(generics.RetrieveUpdateAPIView):
    """
    GET   /api/v1/auth/me/ — current user profile and role.
    PATCH /api/v1/auth/me/ {first_name?, last_name?, email?} — edit your own profile;
          returns the full profile, like GET.
    """
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "patch", "head", "options"]

    def get_serializer_class(self):
        return UserProfileUpdateSerializer if self.request.method == "PATCH" else UserProfileSerializer

    def get_object(self):
        return self.request.user

    def update(self, request, *args, **kwargs):
        user = self.get_object()
        serializer = UserProfileUpdateSerializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(UserProfileSerializer(user).data)


class LogoutView(generics.GenericAPIView):
    """POST /api/v1/auth/logout/ — blacklist the refresh token."""
    serializer_class = LogoutSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            RefreshToken(serializer.validated_data["refresh"]).blacklist()
        except TokenError:
            return Response(
                {"success": False, "message": "Invalid or expired refresh token."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"success": True, "message": "Logged out."})
