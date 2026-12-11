from fastapi import APIRouter, Depends, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.limiter import limiter
from app.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.user import Token, UserCreate, UserOut
from app.services.auth import authenticate_user, register_user
from app.core.security import create_access_token
from app.schemas.user import OtpRequest, OtpVerify
from app.services.otp import request_otp, verify_otp

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=201)
def register(data: UserCreate, db: Session = Depends(get_db)):
    return register_user(db, data.email, data.password)


@router.post("/login", response_model=Token)
@limiter.limit("5/minute")
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    access_token = authenticate_user(db, form_data.username, form_data.password)
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/me", response_model=UserOut)
def read_me(current_user: User = Depends(get_current_user)):
    return current_user

@router.post("/otp/request", status_code=202)
@limiter.limit("5/minute")
def otp_request(request: Request, data: OtpRequest, db: Session = Depends(get_db)):
    request_otp(db, data.email)
    return {"detail": "A 6-digit code has been sent to your email."}


@router.post("/otp/verify", response_model=Token)
@limiter.limit("10/minute")
def otp_verify(request: Request, data: OtpVerify, db: Session = Depends(get_db)):
    user = verify_otp(db, data.email, data.code)
    token = create_access_token(user.id, user.role)
    return {"access_token": token, "token_type": "bearer"}