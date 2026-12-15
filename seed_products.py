"""Seed demo products (with real images and specs) from DummyJSON. Safe to re-run."""

import httpx

from app.db.session import SessionLocal
from app.models import Category, Product

# DummyJSON category -> (our category name, USD -> INR multiplier)
# Multipliers are lower for electronics so prices look realistic in rupees
# (e.g. some laptops land under 60,000, which the AI bot will need later).
CATEGORIES = {
    "laptops": ("Laptops", 35),
    "smartphones": ("Smartphones", 40),
    "tablets": ("Tablets", 40),
    "mens-watches": ("Men's Watches", 83),
    "womens-bags": ("Women's Bags", 83),
    "sunglasses": ("Sunglasses", 83),
}
PER_CATEGORY = 8


def build_specs(p: dict) -> dict:
    specs = {
        "Brand": p.get("brand"),
        "Warranty": p.get("warrantyInformation"),
        "Return policy": p.get("returnPolicy"),
        "Delivery": p.get("shippingInformation"),
        "Weight": f"{p['weight']} g" if p.get("weight") else None,
        "Rating": f"{p['rating']} / 5" if p.get("rating") else None,
    }
    return {k: v for k, v in specs.items() if v}


def main() -> None:
    with SessionLocal() as db, httpx.Client(timeout=20) as client:
        for slug, (cat_name, rate) in CATEGORIES.items():
            category = db.query(Category).filter_by(name=cat_name).first()
            if not category:
                category = Category(name=cat_name, description=f"{cat_name} collection")
                db.add(category)
                db.flush()  # gives the category an id without committing yet

            resp = client.get(
                f"https://dummyjson.com/products/category/{slug}",
                params={"limit": PER_CATEGORY},
            )
            resp.raise_for_status()

            for p in resp.json()["products"]:
                if db.query(Product).filter_by(name=p["title"]).first():
                    continue  # already seeded
                db.add(
                    Product(
                        name=p["title"],
                        description=p["description"],
                        price=round(p["price"] * rate / 10) * 10,
                        stock=p["stock"],
                        category_id=category.id,
                        image_url=p["thumbnail"],
                        specs=build_specs(p),
                    )
                )
            db.commit()
            print(f"Seeded {cat_name}")


if __name__ == "__main__":
    main()
