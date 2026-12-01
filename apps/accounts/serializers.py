"""Accounts serializers — emailed-code sign-in, profile, logout."""

from django.contrib.auth import get_user_model
from rest_framework import serializers

from .permissions import user_role

User = get_user_model()


class UserProfileSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()
    password_changed_at = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "role", "last_login", "date_joined",
                  "password_changed_at"]
        read_only_fields = fields

    def get_role(self, obj) -> str:
        return user_role(obj)

    def get_password_changed_at(self, obj) -> str | None:
        return None  # Not stored yet; comes with the accounts profile model (contract §9)


class UserProfileUpdateSerializer(serializers.ModelSerializer):
    """
    PATCH /api/v1/auth/me/ — the signed-in user edits their own name and email.
    Username and role can't be changed here. The email is how they sign in (emailed code),
    so it must stay unique, compared case-insensitively like AdminUserSerializer.
    """
    email = serializers.EmailField()

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]
        extra_kwargs = {"first_name": {"allow_blank": False}}

    def validate_email(self, value):
        value = value.strip()
        if User.objects.filter(email__iexact=value).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("Someone already uses this email.")
        return value


class OtpRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class OtpVerifySerializer(serializers.Serializer):
    mfa_token = serializers.CharField()
    code = serializers.CharField(max_length=12)


class OtpResendSerializer(serializers.Serializer):
    mfa_token = serializers.CharField()


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()
