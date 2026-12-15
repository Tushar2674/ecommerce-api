from pydantic import BaseModel


class PaymentStart(BaseModel):
    order_id: int


class RazorpayOrderOut(BaseModel):
    order_id: int
    razorpay_order_id: str
    amount: int  # in paise
    currency: str
    key_id: str


class RazorpayVerify(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class PaymentOut(BaseModel):
    order_id: int
    status: str
