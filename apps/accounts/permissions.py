"""
Role permissions for the admin dashboard API.

Roles map onto Django's built-in flags (no custom user model needed):
- Staff (role "admin") → is_staff=True
- SuperAdmin           → is_superuser=True (also counts as staff)

What each role may do is the CAPABILITIES table below. Staff run the website: CMS content,
contact enquiries and donation totals with no donor names. SuperAdmins also run the money and
governance side. The dashboard mirrors this table in src/lib/permissions.ts; keep them in step.
"""

from rest_framework.permissions import SAFE_METHODS, BasePermission

STAFF_CAPABILITIES = frozenset({
    "overview.totals",   # dashboard KPIs, trend and campaign totals; never donor names
    "content.manage",    # programs, gallery, hero, impact stats, about, team, events, FAQs, pages
    "enquiries.manage",
})

CAPABILITIES = {
    "admin": STAFF_CAPABILITIES | {"volunteers.manage"},
    "superadmin": STAFF_CAPABILITIES | {
        "volunteers.manage",     # volunteer applications from the site's Get Involved form
        "donations.view",        # donations, donors, receipts: anything with donor PII
        "donations.manage",      # resend / regenerate receipts
        "donations.export",      # donation and donor CSVs
        "subscriptions.manage",
        "transactions.view",
        "transactions.refund",
        "reconciliation.view",
        "reports.view",
        "campaigns.manage",      # create / edit / delete donation campaigns and preset amounts
        "admins.manage",
        "settings.foundation",
        "logs.view",
    },
}

ALL_CAPABILITIES = frozenset().union(*CAPABILITIES.values())


def user_role(user) -> str:
    if user.is_superuser:
        return "superadmin"
    if user.is_staff:
        return "admin"
    return "user"


def has_capability(user, capability: str) -> bool:
    """Whether an active dashboard user's role grants `capability`."""
    if not (user and user.is_authenticated and user.is_active):
        return False
    return capability in CAPABILITIES.get(user_role(user), frozenset())


def HasCapability(read: str, write: str | None = None):
    """
    Permission class needing `read` for safe methods (GET, HEAD, OPTIONS) and `write` for
    the rest, e.g. HasCapability("overview.totals", write="campaigns.manage"). Without
    `write`, every method needs `read`.

    Capability names are checked here, at import time, so a typo fails loudly instead of
    quietly denying everyone.
    """
    for name in filter(None, (read, write)):
        if name not in ALL_CAPABILITIES:
            raise ValueError(f"Unknown capability: {name!r}")

    class _HasCapability(BasePermission):
        def has_permission(self, request, view):
            needed = read if write is None or request.method in SAFE_METHODS else write
            if has_capability(request.user, needed):
                return True
            # Dashboard users get told it's a Super Admin feature; everyone else, that it's staff only.
            self.message = "SuperAdmin access required." if has_capability(request.user, "overview.totals") else "Admin access required."
            return False

    _HasCapability.__name__ = f"HasCapability({read!r}{f', write={write!r}' if write else ''})"
    return _HasCapability
