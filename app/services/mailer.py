from __future__ import annotations

import smtplib
from email.message import EmailMessage

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class MailerService:
    """Sends transactional email over SMTP when configured; otherwise a no-op stub.

    Never logs recipient addresses or message bodies (PHI-adjacent)."""

    def _send(self, recipient: str, subject: str, body: str, kind: str) -> bool:
        settings = get_settings()
        if not settings.smtp_host:
            logger.info("Mailer not configured; email skipped", extra={"extra_data": {"kind": kind}})
            return False
        msg = EmailMessage()
        msg["From"] = settings.email_from
        msg["To"] = recipient
        msg["Subject"] = subject
        msg.set_content(body)
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
                smtp.ehlo()
                if settings.smtp_port != 25:
                    smtp.starttls()
                    smtp.ehlo()
                if settings.smtp_user:
                    smtp.login(settings.smtp_user, settings.smtp_password)
                smtp.send_message(msg)
            logger.info("Email sent", extra={"extra_data": {"kind": kind}})
            return True
        except (OSError, smtplib.SMTPException) as exc:
            logger.error("Email send failed", extra={"extra_data": {"kind": kind, "err": type(exc).__name__}})
            return False

    def send_verification_email(self, recipient_email: str, verification_token: str) -> bool:
        settings = get_settings()
        link = f"{settings.frontend_origin.rstrip('/')}/verify-email?token={verification_token}"
        return self._send(
            recipient_email,
            "Verify your Discharge Assistant AI email",
            f"Open this link to verify your email address (valid for 24 hours):\n\n{link}\n",
            "verify_email",
        )

    def send_doctor_invitation(self, recipient_email: str, hospital_name: str) -> bool:
        settings = get_settings()
        return self._send(
            recipient_email,
            "You have been invited to a hospital on Discharge Assistant AI",
            f"{hospital_name} invited you to review discharge documents.\n"
            f"Sign in at {settings.frontend_origin.rstrip('/')} to continue.\n",
            "doctor_invite",
        )


def get_mailer() -> MailerService:
    return MailerService()
