"""Accounts serializers — login, profile, password change."""

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .permissions import user_role

User = get_user_model()


class UserProfileSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "role", "last_login", "date_joined"]
        read_only_fields = fields

    def get_role(self, obj) -> str:
        return user_role(obj)


class DashboardTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Login for the admin dashboard: only Admin/SuperAdmin accounts get tokens."""

    def validate(self, attrs):
        data = super().validate(attrs)
        if not (self.user.is_staff or self.user.is_superuser):
            raise AuthenticationFailed("This account does not have dashboard access.")
        data["user"] = UserProfileSerializer(self.user).data
        return data


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)

    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate_new_password(self, value):
        validate_password(value, self.context["request"].user)
        return value


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()
