"""Sending the sign-in email."""

import logging
import smtplib
from email.message import EmailMessage
from typing import Protocol

from app.config import Settings

log = logging.getLogger("app.mail")


class Mailer(Protocol):
    def send(self, to: str, subject: str, body: str) -> None: ...


class SmtpMailer:
    """Sends through an SMTP server: Gmail in production, Mailpit on your laptop."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def send(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self.settings.mail_from
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=15) as smtp:
            if self.settings.smtp_starttls:
                smtp.starttls()
            if self.settings.smtp_username and self.settings.smtp_password:
                smtp.login(self.settings.smtp_username, self.settings.smtp_password)
            smtp.send_message(message)


class LogMailer:
    """For running the API without an email server: writes the email to the log."""

    def send(self, to: str, subject: str, body: str) -> None:
        log.warning("No SMTP_HOST set, so this email was not sent.\nTo: %s\n\n%s", to, body)


def mailer_for(settings: Settings) -> Mailer:
    return SmtpMailer(settings) if settings.smtp_host else LogMailer()
