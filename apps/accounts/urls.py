"""Accounts URL configuration — JWT token and profile endpoints."""

from django.urls import path
from rest_framework_simplejwt.views import (
    TokenRefreshView,
    TokenVerifyView,
)

from . import views

app_name = "accounts"

urlpatterns = [
    # POST /api/v1/auth/token/ — dashboard login (access + refresh + user role)
    path("token/", views.DashboardTokenObtainPairView.as_view(), name="token_obtain_pair"),

    # POST /api/v1/auth/token/refresh/ — get new access token
    path("token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),

    # POST /api/v1/auth/token/verify/ — check if token is valid
    path("token/verify/", TokenVerifyView.as_view(), name="token_verify"),

    # POST /api/v1/auth/logout/ — blacklist refresh token
    path("logout/", views.LogoutView.as_view(), name="logout"),

    # GET /api/v1/auth/me/ — current user profile
    path("me/", views.UserProfileView.as_view(), name="user_profile"),

    # PUT /api/v1/auth/change-password/ — change own password
    path("change-password/", views.ChangePasswordView.as_view(), name="change_password"),
]
