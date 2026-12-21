"""Alert notification helper: sends email via SMTP when configured, otherwise logs only."""
from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

log = logging.getLogger("worker")


def send_alert(subject: str, body: str, to: str | list[str] | None = None,
               attachment: tuple[str, bytes] | None = None) -> str:
    host = os.getenv("SMTP_HOST", "").strip()
    if not host:
        log.warning("ALERT (log-only, SMTP not configured) subject=%s body=%s", subject, body)
        return "log"
    port = int(os.getenv("SMTP_PORT", "1025"))
    sender = os.getenv("SMTP_FROM", "cloudwaste@localhost")
    recipients = to or os.getenv("SMTP_TO", "").strip()
    if isinstance(recipients, str):
        recipients = [r.strip() for r in recipients.split(",") if r.strip()]
    if not recipients:
        recipients = [sender]
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(body)
    if attachment:
        msg.add_attachment(attachment[1], maintype="application", subtype="pdf", filename=attachment[0])
    try:
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            user = os.getenv("SMTP_USER")
            password = os.getenv("SMTP_PASSWORD")
            if user and password:
                smtp.starttls()
                smtp.login(user, password)
            smtp.send_message(msg)
        log.info("alert email sent subject=%s recipients=%s", subject, recipients)
        return "smtp"
    except Exception as e:
        log.error("alert email failed (%s); body=%s", e, body)
        return "error"
