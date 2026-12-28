"""Sends the codes and invitations through a Gmail account (SMTP with an app password).

On this computer it also works without a mail account: the email is shown in the terminal instead.
"""

import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import settings

log = logging.getLogger(__name__)


class MailError(Exception):
    """The email could not be sent. The message is safe to show to the user."""


def mail_connected() -> bool:
    return bool(settings.smtp_user and settings.smtp_password)


def mail_ready() -> bool:
    return mail_connected() or settings.is_local


def send_mail(to: str, subject: str, text: str, html: str | None = None) -> None:
    """`html` is a nicer version of the same text; mail programs that cannot show it use the text."""
    if not mail_connected():
        if not settings.is_local:
            raise MailError("Emails are not available right now")
        log.warning("No mail account is set (SMTP_USER), so this email is only shown here.\nTo: %s\n%s\n\n%s", to, subject, text)
        return
    message = EmailMessage()
    message["From"] = f"TeamMind <{settings.smtp_user}>"
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15,
                              context=ssl.create_default_context()) as server:
            # Google shows app passwords in groups of four; the spaces are not part of the password.
            server.login(settings.smtp_user, settings.smtp_password.replace(" ", ""))
            server.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        log.error("Email not sent: %s", type(error).__name__)  # the full error may hold the address
        raise MailError("We could not send the email. Check the address and try again.") from error
