from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.deps import get_db, require_admin
from app.schemas.audit_logs import AuditLogOut
from app.schemas.dashboard import DashboardOut
from app.schemas.products import ProductOut, ProductPage
from app.services import audit_logs as audit_service
from app.services import dashboard as dashboard_service
from app.services import products as product_service

router = APIRouter(
    prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)]
)


@router.get("/audit-logs", response_model=list[AuditLogOut])
def list_audit_logs(
    entity: str | None = None,
    entity_id: int | None = None,
    user_id: int | None = None,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return audit_service.list_logs(db, entity, entity_id, user_id, page, size)


@router.get("/products", response_model=ProductPage)
def list_all_products(
    search: str | None = Query(default=None, min_length=1, max_length=100),
    category_id: int | None = None,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return product_service.list_products(
        db,
        search=search,
        category_id=category_id,
        min_price=None,
        max_price=None,
        sort="newest",
        page=page,
        size=size,
        include_inactive=True,
    )


@router.get("/products/{product_id}", response_model=ProductOut)
def get_any_product(product_id: int, db: Session = Depends(get_db)):
    return product_service.get_product_admin(db, product_id)


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(db: Session = Depends(get_db)):
    return dashboard_service.get_dashboard(db)
