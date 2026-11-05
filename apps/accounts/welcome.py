"""
Welcome email for a new dashboard user, sent when a Super Admin adds them.

Sign-in is passwordless (apps/accounts/otp.py), so the email carries no password or link token:
it says who added them, with which role, and how to sign in with an emailed code. It goes out
straight away through Resend (apps/accounts/mailer.py), inside the create request.
"""

import logging
from html import escape

from django.conf import settings

from .mailer import EmailSendError, send_email
from .otp import CODE_TTL
from .permissions import user_role

logger = logging.getLogger(__name__)

ROLES = {
    "admin": ("Staff", "the website (programs, gallery, site text), contact enquiries, volunteer "
                       "applications and donation totals"),
    "superadmin": ("Super Admin", "everything Staff can, plus donations, donors, receipts, refunds, "
                                  "reports and dashboard accounts"),
}


def display_name(user) -> str:
    return user.get_full_name() or user.get_username()


def _content(user, added_by) -> dict:
    role, covers = ROLES.get(user_role(user), ROLES["admin"])
    return {
        "name": user.first_name or user.get_username(),
        "inviter": display_name(added_by),
        "inviter_email": added_by.email,
        "email": user.email,
        "role": role,
        "covers": covers,
        "login_url": f"{settings.ADMIN_URL}/login",
        "minutes": CODE_TTL // 60,
        "org": settings.ORG_NAME,
    }


def _text(c: dict) -> str:
    contact = f", contact {c['inviter']} at {c['inviter_email']}" if c["inviter_email"] else f", contact {c['inviter']}"
    return (
        f"Hi {c['name']},\n\n"
        f"{c['inviter']} added you to the {c['org']} admin dashboard as {c['role']}. "
        f"You can manage {c['covers']}.\n\n"
        f"How to sign in (no password needed):\n"
        f"  1. Open {c['login_url']}\n"
        f"  2. Enter your email address: {c['email']}\n"
        f"  3. Enter the 6-digit code we email you. It expires in {c['minutes']} minutes.\n\n"
        f"If you weren't expecting this{contact}.\n"
    )


def _html(c: dict) -> str:
    # Python string, not a Django template, for the same reason as otp._email_html.
    e = {k: escape(str(v)) for k, v in c.items()}
    muted = "margin:0 0 8px;font-size:14px;line-height:1.6;color:#4a5570;"
    step = "margin:0 0 10px;font-size:15px;line-height:1.6;"
    num = ("display:inline-block;width:22px;height:22px;margin-right:8px;border-radius:11px;background:#1b2a4e;"
           "color:#ffffff;font-size:12px;font-weight:700;line-height:22px;text-align:center;")
    contact = f" at <a href=\"mailto:{e['inviter_email']}\" style=\"color:#1b2a4e;\">{e['inviter_email']}</a>" if c["inviter_email"] else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Welcome to the {e['org']} admin dashboard</title></head>
<body style="margin:0;padding:0;background:#f4f6fa;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1f2a44;">
<span style="display:none;max-height:0;overflow:hidden;">{e['inviter']} added you as {e['role']}. Sign in with your email and a code, no password needed.</span>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f6fa;padding:32px 16px;"><tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border-radius:12px;border:1px solid #e3e8f0;">
<tr><td style="padding:32px 32px 8px;">
<p style="margin:0 0 4px;font-size:13px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:#6b7690;">{e['org']} admin</p>
<h1 style="margin:0 0 16px;font-size:22px;line-height:1.3;color:#1b2a4e;">You've been added to the dashboard</h1>
<p style="margin:0 0 12px;font-size:15px;line-height:1.6;">Hi {e['name']}, {e['inviter']} added you as
<span style="display:inline-block;padding:2px 10px;border-radius:999px;background:#fff1e6;color:#c2560c;font-weight:600;font-size:13px;">{e['role']}</span>.</p>
<p style="{muted}margin-bottom:24px;">You can manage {e['covers']}.</p>
<p style="margin:0 0 12px;font-size:13px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:#6b7690;">How to sign in</p>
<p style="{step}"><span style="{num}">1</span>Open the sign-in page: <a href="{e['login_url']}" style="color:#1b2a4e;">{e['login_url']}</a></p>
<p style="{step}"><span style="{num}">2</span>Enter your email address: <strong>{e['email']}</strong></p>
<p style="{step}"><span style="{num}">3</span>Enter the 6-digit code we email you. It expires in {e['minutes']} minutes.</p>
</td></tr>
<tr><td style="padding:12px 32px 8px;">
<a href="{e['login_url']}" style="display:inline-block;padding:12px 22px;border-radius:8px;background:#1b2a4e;color:#ffffff;font-size:15px;font-weight:600;text-decoration:none;">Sign in to the dashboard</a>
</td></tr>
<tr><td style="padding:20px 32px 32px;">
<p style="{muted}">There's no password to remember: every sign-in uses a fresh code sent to this address.</p>
<p style="{muted}margin:0;">If you weren't expecting this, contact {e['inviter']}{contact}.</p>
</td></tr>
</table></td></tr></table>
</body></html>
"""


def _deliver(user, *, subject: str, text: str, html: str, category: str) -> bool:
    """Send through Resend; True when the provider accepted it. Never raises."""
    try:
        send_email(to=[user.email], subject=subject, text=text, html=html, tags={"category": category})
    except EmailSendError:
        logger.warning("%s email to dashboard user %s could not be sent", category, user.pk)
        return False
    except Exception:  # SMTP / console backend errors when Resend is off
        logger.exception("%s email to dashboard user %s failed", category, user.pk)
        return False
    return True


def send_welcome_email(user, added_by) -> bool:
    """Email `user` their sign-in steps. True when the provider accepted it; never raises."""
    c = _content(user, added_by)
    return _deliver(user, subject=f"You've been added to the {c['org']} admin dashboard",
                    text=_text(c), html=_html(c), category="dashboard_welcome")


# ---------------------------------------------------------------------------
# Access turned off / back on
# ---------------------------------------------------------------------------

def _card(org: str, title: str, preheader: str, body: str) -> str:
    """The same card layout as the welcome and sign-in code emails, around `body` (already escaped)."""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title></head>
<body style="margin:0;padding:0;background:#f4f6fa;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1f2a44;">
<span style="display:none;max-height:0;overflow:hidden;">{preheader}</span>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f6fa;padding:32px 16px;"><tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border-radius:12px;border:1px solid #e3e8f0;">
<tr><td style="padding:32px;">
<p style="margin:0 0 4px;font-size:13px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:#6b7690;">{org} admin</p>
<h1 style="margin:0 0 16px;font-size:22px;line-height:1.3;color:#1b2a4e;">{title}</h1>
{body}
</td></tr>
</table></td></tr></table>
</body></html>
"""


def send_access_changed_email(user, changed_by, *, active: bool) -> bool:
    """
    Tell `user` a Super Admin turned their dashboard access off (active=False) or back on.
    No reason is given: that's for the Super Admin to say in person. True when Resend accepted it.
    """
    from django.utils import timezone

    c = _content(user, changed_by)
    when = f"{timezone.localtime():%d %b %Y}"
    contact_text = f"{c['inviter']} ({c['inviter_email']})" if c["inviter_email"] else c["inviter"]
    e = {k: escape(str(v)) for k, v in c.items()}
    contact_html = (f"{e['inviter']} at <a href=\"mailto:{e['inviter_email']}\" style=\"color:#1b2a4e;\">{e['inviter_email']}</a>"
                    if c["inviter_email"] else e["inviter"])
    p = "margin:0 0 12px;font-size:15px;line-height:1.6;"
    muted = "margin:0;font-size:14px;line-height:1.6;color:#4a5570;"

    if active:
        subject = f"Your {c['org']} admin dashboard access is back on"
        title = "Your access is back on"
        text = (
            f"Hi {c['name']},\n\n"
            f"{c['inviter']} turned your access to the {c['org']} admin dashboard back on ({when}). "
            f"Your role is {c['role']}.\n\n"
            f"To sign in, open {c['login_url']}, enter {c['email']} and the 6-digit code we email you.\n\n"
            f"Questions? Contact {contact_text}.\n"
        )
        body = (
            f'<p style="{p}">Hi {e["name"]}, {e["inviter"]} turned your access back on ({when}). Your role is <strong>{e["role"]}</strong>.</p>'
            f'<p style="{p}">To sign in, open the sign-in page, enter <strong>{e["email"]}</strong> and the 6-digit code we email you.</p>'
            f'<p style="margin:8px 0 20px;"><a href="{e["login_url"]}" style="display:inline-block;padding:12px 22px;border-radius:8px;'
            f'background:#1b2a4e;color:#ffffff;font-size:15px;font-weight:600;text-decoration:none;">Sign in to the dashboard</a></p>'
            f'<p style="{muted}">Questions? Contact {contact_html}.</p>'
        )
        preheader = "You can sign in to the admin dashboard again."
        category = "dashboard_reactivated"
    else:
        subject = f"Your {c['org']} admin dashboard access was turned off"
        title = "Your access was turned off"
        text = (
            f"Hi {c['name']},\n\n"
            f"{c['inviter']} turned off your access to the {c['org']} admin dashboard ({when}). "
            f"You've been signed out and can't sign in until a Super Admin turns it back on.\n\n"
            f"If you think this is a mistake, contact {contact_text}.\n"
        )
        body = (
            f'<p style="{p}">Hi {e["name"]}, {e["inviter"]} turned off your access to the admin dashboard ({when}).</p>'
            f'<p style="{p}">You\'ve been signed out everywhere and can\'t sign in until a Super Admin turns your access back on.</p>'
            f'<p style="{muted}">If you think this is a mistake, contact {contact_html}.</p>'
        )
        preheader = "You've been signed out of the admin dashboard."
        category = "dashboard_deactivated"

    html = _card(e["org"], title, preheader, body)
    return _deliver(user, subject=subject, text=text, html=html, category=category)
