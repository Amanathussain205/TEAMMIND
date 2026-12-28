"""The email an invited person gets: where they were invited, and a button that opens the page to create an account.

The person's and the organization's name are typed by strangers, and this email is sent in our name to anyone they
choose. So a name that looks like a link or an address is left out, the subject holds no name at all, and the HTML
version escapes everything. The number of emails is limited in app/core/limits.py.
"""

import re
from dataclasses import dataclass
from datetime import date
from html import escape

from app.core.config import settings

LINK_LIKE = re.compile(r"://|www\.|@|\w\.\w", re.IGNORECASE)  # mail programs turn "example.com" into a link


@dataclass(frozen=True)
class InvitationEmail:
    subject: str
    text: str
    html: str


def _safe(name: str, instead: str) -> str:
    return instead if LINK_LIKE.search(name) else name


def write_invitation(*, email: str, invited_by: str, organization: str, team: str, role: str, until: date,
                     has_account: bool) -> InvitationEmail:
    """`has_account`: the address already belongs to another organization. Only the owner of the mailbox reads that;
    the admin who invited them is never told."""
    who, where = _safe(invited_by, "An admin"), _safe(organization, "their organization")
    last_day = f"{until.day} {until:%B %Y}"
    link = settings.site_url if has_account else f"{settings.site_url}/#invited"
    invitation = f"{who} has invited you to join the {team} team of {where} on TeamMind, as {role}."
    about = "TeamMind answers your team's questions from your team's own documents, and shows where each answer comes from."
    if has_account:
        how = (f"One thing to know: {email} already has a TeamMind account in another organization, and one email address "
               f"can belong to only one. To accept, ask {who if who != 'An admin' else 'the admin'} to invite another address of yours.")
        button = "Open TeamMind"
    else:
        how = f"To accept, create your account with this email address: {email}. The invitation is open until {last_day}."
        button = "Create your account"
    ignore = "If you did not expect this invitation, you can ignore this email. Nothing happens until you create an account."

    text = f"Hello,\n\n{invitation}\n\n{about}\n\n{how}\n\n{button}: {link}\n\n{ignore}\n\nTeamMind\n"
    paragraph = '<p style="margin:0 0 16px;font-size:16px;line-height:1.5;color:#2b2320">{}</p>'
    html = f"""\
<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>TeamMind</title></head>
<body style="margin:0;padding:24px 12px;background:#f6f3ec;font-family:Arial,Helvetica,sans-serif">
<table role="presentation" align="center" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border-radius:14px">
<tr><td style="padding:32px">
<p style="margin:0 0 24px;font-size:20px;font-weight:bold;color:#2b1408">TeamMind</p>
<h1 style="margin:0 0 16px;font-size:24px;line-height:1.3;color:#2b1408">You are invited to the {escape(team)} team</h1>
{paragraph.format(escape(invitation))}
{paragraph.format(escape(about))}
{paragraph.format(escape(how))}
<p style="margin:24px 0"><a href="{escape(link)}" style="display:inline-block;padding:14px 24px;background:#2b1408;color:#ffffff;font-size:16px;font-weight:bold;text-decoration:none;border-radius:10px">{button}</a></p>
<p style="margin:0;font-size:13px;line-height:1.5;color:#6b5f58">{escape(ignore)}</p>
</td></tr></table>
</body></html>
"""
    return InvitationEmail(f"You are invited to the {team} team on TeamMind", text, html)
