import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.models import AuditLog
from app.models.otp_code import OtpCode
from app.models.user import User
from app.services.mailer import send_email


def _now() -> datetime:
    # The database columns are naive, so we store UTC without the timezone tag.
    return datetime.now(UTC).replace(tzinfo=None)


def _hash(email: str, code: str) -> str:
    """HMAC of email + code, so a leaked database does not reveal usable codes."""
    key = settings.jwt_secret.encode()
    return hmac.new(key, f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


def request_otp(db: Session, email: str) -> None:
    email = email.strip().lower()
    now = _now()

    recent = db.scalar(
        select(func.count())
        .select_from(OtpCode)
        .where(
            OtpCode.email == email, OtpCode.created_at >= now - timedelta(minutes=10)
        )
    )
    if recent >= settings.otp_max_requests_per_10min:
        raise HTTPException(
            429, "Too many codes requested. Try again in a few minutes."
        )

    # Only the newest code may work: cancel any earlier unused ones.
    db.execute(
        update(OtpCode)
        .where(OtpCode.email == email, OtpCode.used.is_(False))
        .values(used=True)
    )

    code = f"{secrets.randbelow(1_000_000):06d}"
    db.add(
        OtpCode(
            email=email,
            code_hash=_hash(email, code),
            expires_at=now + timedelta(minutes=settings.otp_ttl_minutes),
            created_at=now,
        )
    )
    db.commit()

    try:
        send_email(
            email,
            "Your Shopyholic login code",
            f"<p>Your login code is <b style='font-size:20px'>{code}</b>.</p>"
            f"<p>It expires in {settings.otp_ttl_minutes} minutes. "
            "If you did not request it, ignore this email.</p>",
        )
    except Exception as exc:
        raise HTTPException(503, "Could not send the email. Please try again.") from exc


def verify_otp(db: Session, email: str, code: str) -> User:
    email = email.strip().lower()
    invalid = HTTPException(400, "Invalid or expired code.")

    row = db.scalar(
        select(OtpCode)
        .where(OtpCode.email == email, OtpCode.used.is_(False))
        .order_by(OtpCode.id.desc())
    )
    if (
        row is None
        or row.expires_at < _now()
        or row.attempts >= settings.otp_max_attempts
    ):
        raise invalid

    # Count the attempt before checking, so wrong guesses are always recorded.
    row.attempts += 1
    db.commit()
    if not hmac.compare_digest(row.code_hash, _hash(email, code)):
        raise invalid

    row.used = True
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        # First login by email creates the account. Nobody knows this random password.
        user = User(
            email=email,
            password_hash=hash_password(secrets.token_urlsafe(32)),
            role="customer",
        )
        db.add(user)
        db.flush()  # assigns user.id before we log it

    db.add(
        AuditLog(user_id=user.id, action="login_otp", entity="user", entity_id=user.id)
    )
    db.commit()
    return user
