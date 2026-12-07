from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.cache import bump_products_version
from app.models.category import Category
from app.models.product import Product
from app.schemas.products import ProductCreate, ProductUpdate


def _get_or_404(db: Session, product_id: int) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


def create_product(db: Session, data: ProductCreate) -> Product:
    if db.get(Category, data.category_id) is None:
        raise HTTPException(status_code=404, detail="Category not found")
    product = Product(**data.model_dump())
    db.add(product)
    db.commit()
    bump_products_version()
    db.refresh(product)
    return product


def get_product(db: Session, product_id: int) -> Product:
    product = _get_or_404(db, product_id)
    if not product.is_active:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


def get_product_admin(db: Session, product_id: int) -> Product:
    """Like get_product, but also returns inactive products (admin use only)."""
    return _get_or_404(db, product_id)


def update_product(db: Session, product_id: int, data: ProductUpdate) -> Product:
    product = _get_or_404(db, product_id)

    changes = {}
    for key, value in data.model_dump(exclude_unset=True).items():
        if value is not None or key == "description":
            changes[key] = value

    if "category_id" in changes and db.get(Category, changes["category_id"]) is None:
        raise HTTPException(status_code=404, detail="Category not found")

    for key, value in changes.items():
        setattr(product, key, value)
    db.commit()
    bump_products_version()
    db.refresh(product)
    return product


def delete_product(db: Session, product_id: int) -> None:
    product = get_product(db, product_id)
    product.is_active = False
    db.commit()
    bump_products_version()
    db.refresh(product)


def list_products(
    db: Session,
    search: str | None,
    category_id: int | None,
    min_price: Decimal | None,
    max_price: Decimal | None,
    sort: str,
    page: int,
    size: int,
    include_inactive: bool = False,
) -> dict:
    stmt = select(Product)
    if not include_inactive:
        stmt = stmt.where(Product.is_active.is_(True))

    if search is not None:
        stmt = stmt.where(Product.name.startswith(search, autoescape=True))
    if category_id is not None:
        stmt = stmt.where(Product.category_id == category_id)
    if min_price is not None:
        stmt = stmt.where(Product.price >= min_price)
    if max_price is not None:
        stmt = stmt.where(Product.price <= max_price)

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))

    orders = {
        "newest": Product.created_at.desc(),
        "price_asc": Product.price.asc(),
        "price_desc": Product.price.desc(),
        "name": Product.name.asc(),
    }
    stmt = stmt.order_by(orders[sort], Product.id)
    stmt = stmt.offset((page - 1) * size).limit(size)

    items = db.execute(stmt).scalars().all()
    return {"items": items, "total": total, "page": page, "size": size}
