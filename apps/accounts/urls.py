"""Accounts URL configuration — JWT token endpoints."""

from django.urls import path
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
    TokenVerifyView,
)

app_name = "accounts"

urlpatterns = [
    # POST /api/v1/auth/token/ — get access + refresh tokens
    path("token/", TokenObtainPairView.as_view(), name="token_obtain_pair"),

    # POST /api/v1/auth/token/refresh/ — get new access token
    path("token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),

    # POST /api/v1/auth/token/verify/ — check if token is valid
    path("token/verify/", TokenVerifyView.as_view(), name="token_verify"),
]
