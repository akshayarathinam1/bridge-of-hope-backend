"""
Make sure one dashboard owner exists, without a shell.

Render's free plan has no Shell tab, so build.sh runs this on every deploy. Set
ADMIN_BOOTSTRAP_EMAIL (and optionally ADMIN_BOOTSTRAP_NAME) in the Render environment; with it
unset the command does nothing. Sign-in is by emailed code only, so the account gets an
unusable password. Safe to run repeatedly: it only creates the user, or re-enables dashboard
access on an existing one.
"""

import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create or re-enable the dashboard owner named by ADMIN_BOOTSTRAP_EMAIL."

    def handle(self, *args, **options):
        email = os.environ.get("ADMIN_BOOTSTRAP_EMAIL", "").strip()
        if not email:
            self.stdout.write("ADMIN_BOOTSTRAP_EMAIL not set; nothing to do.")
            return

        User = get_user_model()
        name = os.environ.get("ADMIN_BOOTSTRAP_NAME", "").strip()
        user = User.objects.filter(email__iexact=email).order_by("id").first()

        if user is None:
            fields = {"email": email, "is_staff": True, "is_superuser": True, "is_active": True}
            if name:
                fields["first_name"] = name.split(" ", 1)[0]
                fields["last_name"] = name.split(" ", 1)[1] if " " in name else ""
            if User.USERNAME_FIELD != "email":
                fields[User.USERNAME_FIELD] = email
            user = User(**fields)
            user.set_unusable_password()
            user.save()
            self.stdout.write(self.style.SUCCESS(f"Created dashboard owner {email}."))
            return

        changed = [f for f, want in (("is_staff", True), ("is_superuser", True), ("is_active", True))
                   if getattr(user, f) != want]
        for f in changed:
            setattr(user, f, True)
        if changed:
            user.save(update_fields=changed)
            self.stdout.write(self.style.SUCCESS(f"Re-enabled dashboard access for {email}."))
        else:
            self.stdout.write(f"{email} already has dashboard access.")
