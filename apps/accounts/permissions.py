"""
Role permissions for the admin dashboard API.

Roles map onto Django's built-in flags (no custom user model needed):
- Admin      → is_staff=True
- SuperAdmin → is_superuser=True (also counts as Admin)
"""

from rest_framework.permissions import BasePermission


def user_role(user) -> str:
    if user.is_superuser:
        return "superadmin"
    if user.is_staff:
        return "admin"
    return "user"


class IsAdmin(BasePermission):
    """Admin or SuperAdmin."""
    message = "Admin access required."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and (user.is_staff or user.is_superuser))


class IsSuperAdmin(BasePermission):
    """SuperAdmin only — exports, refunds, cancellations, user management."""
    message = "SuperAdmin access required."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and user.is_superuser)
