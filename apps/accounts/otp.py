"""
Passwordless dashboard sign-in: an emailed 6-digit code.

Flow (docs/backend-contract.md §12 in the admin repo):
1. POST /auth/otp/request/ {email} → a code is emailed, the client gets a signed `mfa_token`.
2. POST /auth/2fa/verify/ {mfa_token, code} → JWT access + refresh.
3. POST /auth/2fa/resend/ {mfa_token} → a fresh code (at most once every 30 seconds).

Challenges live in the cache only: the code is stored as an HMAC, never in plain text, each
challenge allows 5 wrong tries, and it is deleted as soon as it is used.
"""

import secrets
import time
from html import escape

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.cache import cache
from django.db.models import Q
from django.utils.crypto import constant_time_compare, salted_hmac

from .mailer import EmailSendError, send_email

User = get_user_model()
DASHBOARD_USER = Q(is_staff=True) | Q(is_superuser=True)

CODE_TTL = 10 * 60          # seconds a code (and its mfa_token) stays valid
MAX_ATTEMPTS = 5            # wrong codes allowed per challenge
RESEND_COOLDOWN = 30        # seconds between emails for one challenge
_SALT = "accounts.dashboard-otp"


class OtpError(Exception):
    """Shown to the user as-is; always a 400."""


class OtpDeliveryError(OtpError):
    """The code email could not be sent (Resend down or misconfigured); a 503."""


def _key(cid: str) -> str:
    return f"dashboard-otp:{cid}"


def _hash(cid: str, code: str) -> str:
    return salted_hmac(_SALT, f"{cid}:{code}").hexdigest()


def _new_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def mask_email(email: str) -> str:
    """'rathinamakshaya4@gmail.com' → 'r•••@gmail.com'."""
    name, _, domain = email.partition("@")
    return f"{name[:1]}•••@{domain}" if domain else "your email"


def _email_text(name: str, code: str, minutes: int, org: str) -> str:
    return (
        f"Hi {name},\n\n"
        f"Your sign-in code for the {org} admin dashboard is:\n\n"
        f"    {code}\n\n"
        f"It expires in {minutes} minutes and works once. If you didn't try to sign in, "
        f"you can ignore this email.\n"
    )


def _email_html(name: str, code: str, minutes: int, org: str) -> str:
    # Built in Python rather than a Django template: Django 5.1's test client can't render
    # templates on Python 3.14. Inline styles because most mail clients drop <style>.
    name, org = escape(name), escape(org)
    muted = "margin:0 0 8px;font-size:14px;line-height:1.6;color:#4a5570;"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Your sign-in code</title></head>
<body style="margin:0;padding:0;background:#f4f6fa;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1f2a44;">
<span style="display:none;max-height:0;overflow:hidden;">Your {org} sign-in code is {code}. It expires in {minutes} minutes.</span>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f6fa;padding:32px 16px;"><tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;background:#ffffff;border-radius:12px;border:1px solid #e3e8f0;">
<tr><td style="padding:32px 32px 8px;">
<p style="margin:0 0 4px;font-size:13px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:#6b7690;">{org} admin</p>
<h1 style="margin:0 0 16px;font-size:22px;line-height:1.3;color:#1b2a4e;">Your sign-in code</h1>
<p style="margin:0 0 24px;font-size:15px;line-height:1.6;">Hi {name}, enter this code on the sign-in page to open the admin dashboard.</p>
</td></tr>
<tr><td align="center" style="padding:0 32px;">
<div style="display:inline-block;padding:16px 24px;border-radius:10px;background:#eef2fb;font-family:Consolas,'Liberation Mono',monospace;font-size:32px;font-weight:700;letter-spacing:10px;color:#1b2a4e;">{code}</div>
</td></tr>
<tr><td style="padding:24px 32px 32px;">
<p style="{muted}">It expires in {minutes} minutes and works once.</p>
<p style="{muted}margin:0;">If you didn't try to sign in, you can ignore this email. Nobody can sign in without this code.</p>
</td></tr>
</table></td></tr></table>
</body></html>
"""


def _send(user, code: str) -> None:
    """Email the code through Resend (apps/accounts/mailer.py)."""
    args = (user.first_name or user.get_username(), code, CODE_TTL // 60, settings.ORG_NAME)
    try:
        send_email(
            to=[user.email],
            subject=f"{code} is your {settings.ORG_NAME} sign-in code",
            text=_email_text(*args),
            html=_email_html(*args),
            tags={"category": "dashboard_otp"},
        )
    except EmailSendError as exc:
        raise OtpDeliveryError("We couldn't send the code email. Try again in a minute.") from exc


def start_challenge(email: str) -> tuple[str, str]:
    """
    Email a code to the dashboard user with this address and return (mfa_token, email_hint).

    Unknown, inactive or non-dashboard addresses get a token that can never verify and the same
    hint shape, so the response doesn't reveal which emails have accounts.
    """
    email = (email or "").strip()
    cid = secrets.token_urlsafe(16)
    user = (
        User.objects.filter(email__iexact=email, is_active=True)
        .filter(DASHBOARD_USER)
        .order_by("id")
        .first()
    )
    if user:
        code = _new_code()
        _send(user, code)  # before caching, so a failed send leaves no live challenge
        cache.set(_key(cid), {
            "user_id": user.pk, "code": _hash(cid, code), "attempts": 0, "sent_at": time.time(),
        }, CODE_TTL)
    token = signing.dumps({"cid": cid}, salt=_SALT)
    return token, mask_email(user.email if user else email)


def _load(mfa_token: str) -> tuple[str, dict]:
    try:
        cid = signing.loads(mfa_token or "", salt=_SALT, max_age=CODE_TTL)["cid"]
    except (signing.BadSignature, KeyError, TypeError):
        raise OtpError("This sign-in attempt expired. Start again.")
    challenge = cache.get(_key(cid))
    if not challenge:
        raise OtpError("This sign-in attempt expired. Start again.")
    return cid, challenge


def verify(mfa_token: str, code: str):
    """Return the user for a correct code; the challenge is used up either way once it succeeds."""
    cid, challenge = _load(mfa_token)
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) == 6 and constant_time_compare(challenge["code"], _hash(cid, code)):
        cache.delete(_key(cid))
        user = User.objects.filter(pk=challenge["user_id"], is_active=True).filter(DASHBOARD_USER).first()
        if not user:
            raise OtpError("This account does not have dashboard access.")
        return user

    challenge["attempts"] += 1
    if challenge["attempts"] >= MAX_ATTEMPTS:
        cache.delete(_key(cid))
        raise OtpError("Too many wrong codes. Start again to get a new one.")
    cache.set(_key(cid), challenge, CODE_TTL)
    raise OtpError("That code is not right. Check your email and try again.")


def resend(mfa_token: str) -> None:
    """Email a fresh code for the same challenge, replacing the old one."""
    cid, challenge = _load(mfa_token)
    wait = RESEND_COOLDOWN - (time.time() - challenge["sent_at"])
    if wait > 0:
        raise OtpError(f"Wait {int(wait) + 1} seconds before asking for another code.")
    user = User.objects.filter(pk=challenge["user_id"], is_active=True).first()
    if not user:
        raise OtpError("This sign-in attempt expired. Start again.")
    code = _new_code()
    _send(user, code)  # before replacing, so a failed send keeps the previous code working
    challenge.update(code=_hash(cid, code), attempts=0, sent_at=time.time())
    cache.set(_key(cid), challenge, CODE_TTL)
