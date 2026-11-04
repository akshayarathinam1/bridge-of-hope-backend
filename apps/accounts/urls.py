"""Accounts URL configuration — emailed-code sign-in, JWT refresh and profile endpoints."""

from django.urls import path
from rest_framework_simplejwt.views import (
    TokenRefreshView,
    TokenVerifyView,
)

from . import views

app_name = "accounts"

urlpatterns = [
    # Dashboard sign-in by emailed code (no passwords):
    # POST /api/v1/auth/otp/request/ — email a 6-digit code, get an mfa_token
    path("otp/request/", views.OtpRequestView.as_view(), name="otp_request"),
    # POST /api/v1/auth/2fa/verify/ — code → access + refresh + user role
    path("2fa/verify/", views.OtpVerifyView.as_view(), name="otp_verify"),
    # POST /api/v1/auth/2fa/resend/ — email a fresh code
    path("2fa/resend/", views.OtpResendView.as_view(), name="otp_resend"),

    # POST /api/v1/auth/token/refresh/ — get new access token
    path("token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),

    # POST /api/v1/auth/token/verify/ — check if token is valid
    path("token/verify/", TokenVerifyView.as_view(), name="token_verify"),

    # POST /api/v1/auth/logout/ — blacklist refresh token
    path("logout/", views.LogoutView.as_view(), name="logout"),

    # GET /api/v1/auth/me/ — current user profile
    path("me/", views.UserProfileView.as_view(), name="user_profile"),
]
