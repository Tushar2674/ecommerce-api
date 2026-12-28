"""Create clearly labelled DEMO customers and orders so the dashboard has data.

    python -m scripts.seed_demo_orders            # create demo data
    python -m scripts.seed_demo_orders --reset    # delete old demo data, then create
    python -m scripts.seed_demo_orders --clear    # delete demo data only

Demo customers use emails like demo.first.last@example.com.
"""

import random
import secrets
import sys
from datetime import datetime, timedelta
from decimal import Decimal

import bcrypt
from sqlalchemy import delete, select

from app.core.cache import bump_products_version
from app.db.session import SessionLocal
from app.models import Order, OrderItem, Product, User
from app.models.payment import Payment

DEMO_LIKE = "demo.%@example.com"
CUSTOMERS = 28
ORDERS = 230
HISTORY_DAYS = 60
NOW = datetime.now().replace(microsecond=0)

FIRST = [
    "Aarav",
    "Vivaan",
    "Aditya",
    "Ishaan",
    "Kabir",
    "Rohan",
    "Arjun",
    "Karan",
    "Neha",
    "Priya",
    "Ananya",
    "Isha",
    "Kavya",
    "Riya",
    "Sneha",
    "Pooja",
    "Meera",
    "Tanvi",
    "Simran",
    "Divya",
    "Rahul",
    "Sanjay",
    "Nikhil",
    "Aisha",
]
LAST = [
    "Sharma",
    "Verma",
    "Gupta",
    "Singh",
    "Yadav",
    "Mehta",
    "Reddy",
    "Nair",
    "Khan",
    "Kapoor",
    "Malhotra",
    "Chauhan",
    "Joshi",
    "Bansal",
]


def clear(db) -> int:
    user_ids = db.scalars(select(User.id).where(User.email.like(DEMO_LIKE))).all()
    if not user_ids:
        return 0
    order_ids = db.scalars(select(Order.id).where(Order.user_id.in_(user_ids))).all()
    if order_ids:
        db.execute(delete(Payment).where(Payment.order_id.in_(order_ids)))
        db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
        db.execute(delete(Order).where(Order.id.in_(order_ids)))
    db.execute(delete(User).where(User.id.in_(user_ids)))
    db.commit()
    return len(user_ids)


def random_time(rng: random.Random) -> datetime:
    # more recent days are more likely, which makes the shop look like it is growing
    days_ago = int(HISTORY_DAYS * rng.random() ** 1.25)
    ts = (NOW - timedelta(days=days_ago)).replace(
        hour=rng.randint(9, 23), minute=rng.randint(0, 59), second=rng.randint(0, 59)
    )
    if ts > NOW:
        ts = NOW - timedelta(minutes=rng.randint(1, 120))
    return ts


def seed(db, rng: random.Random) -> None:
    products = db.scalars(
        select(Product).where(
            Product.is_active.is_(True),
            Product.image_url.is_not(None),
            Product.image_url != "",
        )
    ).all()
    if not products:
        raise SystemExit("No active products with pictures found. Seed products first.")
    popularity = [min(rng.paretovariate(1.2), 25) for _ in products]

    # one random, unknown password for every demo account (nobody can log in as them)
    password_hash = bcrypt.hashpw(
        secrets.token_urlsafe(24).encode(), bcrypt.gensalt()
    ).decode()
    combos = [(f, last) for f in FIRST for last in LAST]
    rng.shuffle(combos)
    customers = []
    for first, last in combos[:CUSTOMERS]:
        created = NOW - timedelta(days=(HISTORY_DAYS + 8) * rng.random() ** 1.4)
        customer = User(
            email=f"demo.{first.lower()}.{last.lower()}@example.com",
            password_hash=password_hash,
            role="customer",
            created_at=created,
            updated_at=created,
        )
        db.add(customer)
        customers.append(customer)
    db.flush()

    made = 0
    revenue = Decimal(0)
    for _ in range(ORDERS):
        ts = random_time(rng)
        eligible = [c for c in customers if c.created_at <= ts]
        if not eligible:
            continue
        customer = rng.choice(eligible)

        lines = {}
        for product in rng.choices(
            products, popularity, k=rng.choices([1, 2, 3], [60, 30, 10])[0]
        ):
            lines[product.id] = (product, rng.choices([1, 2, 3], [75, 20, 5])[0])

        recent = (NOW - ts) < timedelta(days=3)
        weights = [50, 40, 10] if recent else [78, 8, 14]
        status = rng.choices(["paid", "pending", "cancelled"], weights)[0]

        total = sum(p.price * qty for p, qty in lines.values())
        order = Order(
            user_id=customer.id, status=status, total_amount=total, created_at=ts
        )
        db.add(order)
        db.flush()
        for product, qty in lines.values():
            db.add(
                OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    quantity=qty,
                    unit_price=product.price,
                )
            )
        if status == "paid":
            revenue += total
            db.add(
                Payment(
                    order_id=order.id,
                    method="razorpay",
                    status="paid",
                    amount=total,
                    currency="INR",
                    created_at=ts,
                    updated_at=ts,
                )
            )
        elif status == "pending" and rng.random() < 0.5:
            db.add(
                Payment(
                    order_id=order.id,
                    method="cod",
                    status="cod_pending",
                    amount=total,
                    currency="INR",
                    created_at=ts,
                    updated_at=ts,
                )
            )
        made += 1

    # a few low-stock products so the dashboard's stock table has content
    for product, stock in zip(rng.sample(products, 5), [0, 1, 3, 4, 5], strict=True):
        product.stock = stock
        print(f"  stock set to {stock}: {product.name}")

    db.commit()
    bump_products_version()
    print(f"Created {len(customers)} demo customers and {made} orders")
    print(f"Paid demo revenue: Rs {revenue:,.0f}")


def main() -> None:
    args = set(sys.argv[1:])
    rng = random.Random(42)
    with SessionLocal() as db:
        if args & {"--reset", "--clear"}:
            print("Removed demo customers:", clear(db))
            if "--clear" in args:
                return
        elif db.scalar(select(User.id).where(User.email.like(DEMO_LIKE)).limit(1)):
            raise SystemExit("Demo data already exists. Use --reset to recreate it.")
        seed(db, rng)


if __name__ == "__main__":
    main()
