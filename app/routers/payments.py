import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.payment import (
    PaymentOut,
    PaymentStart,
    RazorpayOrderOut,
    RazorpayVerify,
)
from app.services import payments as payment_service

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post("/razorpay/create", response_model=RazorpayOrderOut)
def razorpay_create(
    data: PaymentStart,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return payment_service.create_razorpay_order(db, user, data.order_id)


@router.post("/razorpay/verify", response_model=PaymentOut)
def razorpay_verify(
    data: RazorpayVerify,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    payment = payment_service.verify_checkout(
        db,
        user,
        data.razorpay_order_id,
        data.razorpay_payment_id,
        data.razorpay_signature,
    )
    return {"order_id": payment.order_id, "status": payment.status}


@router.post("/cod", response_model=PaymentOut)
def cash_on_delivery(
    data: PaymentStart,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    payment = payment_service.create_cod_payment(db, user, data.order_id)
    return {"order_id": payment.order_id, "status": payment.status}


@router.post("/razorpay/webhook")
async def razorpay_webhook(request: Request, db: Session = Depends(get_db)):
    raw_body = await request.body()  # the signature covers these exact bytes
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not payment_service.webhook_signature_valid(raw_body, signature):
        raise HTTPException(400, "Invalid signature")

    event = json.loads(raw_body)
    if event.get("event") in ("payment.captured", "order.paid"):
        entity = event["payload"]["payment"]["entity"]
        try:
            await run_in_threadpool(
                payment_service.mark_paid, db, entity["order_id"], entity["id"], None
            )
        except HTTPException:
            pass  # unknown order: acknowledge anyway so Razorpay stops retrying
    return {"status": "ok"}
