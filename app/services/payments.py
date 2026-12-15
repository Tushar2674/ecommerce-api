import hashlib
import hmac
from decimal import Decimal

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Order, Payment, User
from app.services.audit_logs import log_action

RAZORPAY_API = "https://api.razorpay.com/v1"


def _paise(amount: Decimal) -> int:
    return int((amount * 100).to_integral_value())


def _own_pending_order(db: Session, user: User, order_id: int) -> Order:
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise HTTPException(404, "Order not found")
    if order.status != "pending":
        raise HTTPException(409, f"Order is already {order.status}")
    return order


def create_razorpay_order(db: Session, user: User, order_id: int) -> dict:
    if not settings.razorpay_key_id or not settings.razorpay_key_secret:
        raise HTTPException(503, "Online payments are not configured.")
    order = _own_pending_order(db, user, order_id)

    # Retrying checkout reuses the same Razorpay order instead of making a new one.
    payment = db.scalar(
        select(Payment).where(
            Payment.order_id == order.id,
            Payment.method == "razorpay",
            Payment.status == "created",
        )
    )
    if payment is None:
        try:
            resp = httpx.post(
                f"{RAZORPAY_API}/orders",
                auth=(settings.razorpay_key_id, settings.razorpay_key_secret),
                json={
                    "amount": _paise(order.total_amount),
                    "currency": "INR",
                    "receipt": f"order_{order.id}",
                },
                timeout=15,
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise HTTPException(502, "Could not reach the payment provider.") from exc
        payment = Payment(
            order_id=order.id,
            method="razorpay",
            status="created",
            amount=order.total_amount,
            razorpay_order_id=resp.json()["id"],
        )
        db.add(payment)
        log_action(db, user.id, "payment.create", "order", order.id)
        db.commit()

    return {
        "order_id": order.id,
        "razorpay_order_id": payment.razorpay_order_id,
        "amount": _paise(order.total_amount),
        "currency": "INR",
        "key_id": settings.razorpay_key_id,
    }


def create_cod_payment(db: Session, user: User, order_id: int) -> Payment:
    order = _own_pending_order(db, user, order_id)
    existing = db.scalar(
        select(Payment).where(Payment.order_id == order.id, Payment.method == "cod")
    )
    if existing:
        return existing
    payment = Payment(
        order_id=order.id,
        method="cod",
        status="cod_pending",
        amount=order.total_amount,
    )
    db.add(payment)
    log_action(db, user.id, "payment.cod", "order", order.id)
    db.commit()
    return payment


def _hmac_hex(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def checkout_signature_valid(
    rz_order_id: str, rz_payment_id: str, signature: str
) -> bool:
    """Razorpay signs 'order_id|payment_id' with your key secret."""
    expected = _hmac_hex(
        settings.razorpay_key_secret, f"{rz_order_id}|{rz_payment_id}".encode()
    )
    return hmac.compare_digest(expected, signature)


def webhook_signature_valid(raw_body: bytes, signature: str) -> bool:
    """Webhooks are signed over the exact raw request body with the webhook secret."""
    if not settings.razorpay_webhook_secret:
        return False
    expected = _hmac_hex(settings.razorpay_webhook_secret, raw_body)
    return hmac.compare_digest(expected, signature)


def mark_paid(
    db: Session, razorpay_order_id: str, razorpay_payment_id: str, actor_id: int | None
) -> Payment:
    """Idempotent: calling it twice (browser + webhook, or webhook retries) is safe."""
    payment = db.scalar(
        select(Payment)
        .where(Payment.razorpay_order_id == razorpay_order_id)
        .with_for_update()
    )
    if payment is None:
        raise HTTPException(404, "Payment not found")
    if payment.status == "paid":
        return payment

    order = db.scalar(
        select(Order).where(Order.id == payment.order_id).with_for_update()
    )
    payment.status = "paid"
    payment.razorpay_payment_id = razorpay_payment_id
    if order.status == "pending":
        order.status = "paid"
        log_action(db, actor_id, "payment.paid", "order", order.id)
    else:
        # Money arrived for an order that was already cancelled: flag it for a refund.
        log_action(db, actor_id, "payment.paid_after_cancel", "order", order.id)
    db.commit()
    return payment


def verify_checkout(
    db: Session, user: User, rz_order_id: str, rz_payment_id: str, signature: str
) -> Payment:
    payment = db.scalar(select(Payment).where(Payment.razorpay_order_id == rz_order_id))
    order = db.get(Order, payment.order_id) if payment else None
    if payment is None or order is None or order.user_id != user.id:
        raise HTTPException(404, "Payment not found")
    if not checkout_signature_valid(rz_order_id, rz_payment_id, signature):
        raise HTTPException(400, "Payment verification failed.")
    return mark_paid(db, rz_order_id, rz_payment_id, user.id)
