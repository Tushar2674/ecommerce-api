import logging

import httpx

from app.core.config import settings

logger = logging.getLogger("uvicorn.error")


def send_email(to: str, subject: str, html: str) -> None:
    """Send through Brevo. With no API key (local dev), print instead of sending."""
    if not settings.brevo_api_key:
        logger.warning("DEV MODE, email to %s | %s | %s", to, subject, html)
        return
    resp = httpx.post(
        "https://api.brevo.com/v3/smtp/email",
        headers={"api-key": settings.brevo_api_key},
        json={
            "sender": {"name": settings.mail_from_name, "email": settings.mail_from},
            "to": [{"email": to}],
            "subject": subject,
            "htmlContent": html,
        },
        timeout=10,
    )
    resp.raise_for_status()
