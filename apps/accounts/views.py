"""Accounts views — dashboard login, profile, password change, logout."""

from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from .serializers import (
    ChangePasswordSerializer,
    DashboardTokenObtainPairSerializer,
    LogoutSerializer,
    UserProfileSerializer,
)


class LoginThrottle(AnonRateThrottle):
    """Per-IP limit on top of django-axes' per-username lockout."""
    rate = "10/minute"
    scope = "login"


class DashboardTokenObtainPairView(TokenObtainPairView):
    """
    POST /api/v1/auth/token/
    Returns access + refresh tokens and the user's profile/role.
    """
    serializer_class = DashboardTokenObtainPairSerializer
    throttle_classes = [LoginThrottle]


class UserProfileView(generics.RetrieveAPIView):
    """GET /api/v1/auth/me/ — current user profile and role."""
    serializer_class = UserProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user


class ChangePasswordView(generics.GenericAPIView):
    """PUT /api/v1/auth/change-password/ — change own password."""
    serializer_class = ChangePasswordSerializer
    permission_classes = [IsAuthenticated]

    def put(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        return Response({"success": True, "message": "Password updated successfully."})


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
