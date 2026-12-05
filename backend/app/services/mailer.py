"""Email sender. Dev mode logs a verification link to the console (no PHI, no SMTP)."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger("email")


def send_email(to: str, subject: str, body: str) -> bool:
    if not settings.smtp_host:
        logger.info("email.skipped no SMTP configured (dev mode), subject=%s", subject)
        return False
    msg = EmailMessage()
    msg["From"] = settings.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
        smtp.starttls()
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(msg)
    return True


def send_verification_email(to: str, link: str) -> None:
    send_email(
        to,
        "Verify your Discharge Assistant account",
        f"Welcome. Confirm your email address to finish creating your account:\n\n{link}\n",
    )
