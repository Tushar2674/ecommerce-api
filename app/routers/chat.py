import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.limiter import limiter
from app.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.rag.agent import ask

log = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """The logged-in user if a valid token was sent, otherwise None (never an error)."""
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    try:
        return get_current_user(token=auth[7:], db=db)
    except HTTPException:
        return None


@router.post("", response_model=ChatResponse)
@limiter.limit("10/minute")
def chat(
    request: Request,
    body: ChatRequest,
    user: User | None = Depends(get_optional_user),
):
    try:
        return ChatResponse(answer=ask(body.message, user.id if user else None))
    except Exception:
        log.exception("chat assistant failed")
        raise HTTPException(
            status_code=503,
            detail="The shopping assistant is busy right now. Please try again in a minute.",
        ) from None
