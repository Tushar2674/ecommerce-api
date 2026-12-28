"""Add more demo products (with images) from DummyJSON. Safe to re-run.

python -m scripts.seed_more_products
"""

from decimal import Decimal

import httpx
from sqlalchemy import select

from app.core.cache import bump_products_version
from app.db.session import SessionLocal
from app.models.category import Category
from app.models.product import Product

# DummyJSON slug -> (shop category name, USD->INR multiplier, max products to add)
PLAN = {
    "mobile-accessories": ("Mobile Accessories", 83, 10),
    "mens-shoes": ("Men's Shoes", 60, 5),
    "womens-shoes": ("Women's Shoes", 60, 5),
    "womens-watches": ("Women's Watches", 20, 5),
}


def fetch(slug: str) -> list[dict]:
    resp = httpx.get(
        f"https://dummyjson.com/products/category/{slug}",
        params={"limit": 30},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()["products"]


def build_specs(p: dict) -> dict:
    specs = {}
    if p.get("brand"):
        specs["Brand"] = p["brand"]
    if p.get("warrantyInformation"):
        specs["Warranty"] = p["warrantyInformation"]
    if p.get("shippingInformation"):
        specs["Delivery"] = p["shippingInformation"]
    if p.get("rating") is not None:
        specs["Rating"] = f"{p['rating']:.1f} / 5"
    return specs


def main() -> None:
    added = 0
    with SessionLocal() as db:
        existing = set(db.scalars(select(Product.name)).all())
        for slug, (cat_name, multiplier, limit) in PLAN.items():
            category = db.scalar(select(Category).where(Category.name == cat_name))
            if category is None:
                category = Category(name=cat_name)
                db.add(category)
                db.flush()
            count = 0
            for p in fetch(slug):
                if count >= limit or p["title"] in existing:
                    continue
                price = max(10, round(float(p["price"]) * multiplier / 10) * 10)
                db.add(
                    Product(
                        name=p["title"],
                        description=p.get("description"),
                        price=Decimal(price),
                        stock=max(int(p.get("stock", 20)), 10),
                        category_id=category.id,
                        is_active=True,
                        image_url=p["thumbnail"],
                        specs=build_specs(p),
                    )
                )
                existing.add(p["title"])
                count += 1
            print(f"{cat_name}: added {count}")
            added += count
        db.commit()
    bump_products_version()
    print("Total added:", added)


if __name__ == "__main__":
    main()
