from datetime import date, datetime, time, timedelta

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models import Order, OrderItem, Product, User
from app.models.category import Category
from app.services import audit_logs as audit_service

DAYS = 30
LOW_STOCK_LIMIT = 5


def _fill_days(rows) -> list[dict]:
    """One point per day for the last DAYS days, with zeros on days without data."""
    by_day = {str(day): float(value or 0) for day, value in rows}
    today = date.today()
    points = []
    for i in range(DAYS - 1, -1, -1):
        day = (today - timedelta(days=i)).isoformat()
        points.append({"day": day, "value": by_day.get(day, 0.0)})
    return points


def _paid_revenue(db: Session, start=None, end=None) -> float:
    stmt = select(func.coalesce(func.sum(Order.total_amount), 0)).where(
        Order.status == "paid"
    )
    if start is not None:
        stmt = stmt.where(Order.created_at >= start)
    if end is not None:
        stmt = stmt.where(Order.created_at < end)
    return float(db.scalar(stmt))


def get_dashboard(db: Session) -> dict:
    today = date.today()
    start = datetime.combine(today - timedelta(days=DAYS - 1), time.min)
    prev_start = start - timedelta(days=DAYS)
    day_start = datetime.combine(today, time.min)
    week_start = datetime.combine(today - timedelta(days=6), time.min)

    # ---- revenue and order numbers
    revenue_total = _paid_revenue(db)
    revenue_30d = _paid_revenue(db, start)
    revenue_prev = _paid_revenue(db, prev_start, start)
    growth = (
        None
        if revenue_prev == 0
        else round((revenue_30d - revenue_prev) / revenue_prev * 100, 1)
    )

    status_rows = db.execute(
        select(Order.status, func.count()).group_by(Order.status)
    ).all()
    status_counts = {status: n for status, n in status_rows}
    orders_total = sum(status_counts.values())
    paid_count = status_counts.get("paid", 0)
    orders_today = db.scalar(
        select(func.count())
        .select_from(Order)
        .where(Order.created_at >= day_start, Order.status != "cancelled")
    )

    # ---- customers
    customers_total = db.scalar(
        select(func.count()).select_from(User).where(User.role == "customer")
    )
    new_customers_7d = db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.role == "customer", User.created_at >= week_start)
    )

    # ---- products and stock
    active_products = db.scalar(
        select(func.count()).select_from(Product).where(Product.is_active.is_(True))
    )
    low_stock_rows = db.execute(
        select(Product.id, Product.name, Product.stock)
        .where(Product.is_active.is_(True), Product.stock <= LOW_STOCK_LIMIT)
        .order_by(Product.stock, Product.id)
    ).all()
    out_of_stock = sum(1 for row in low_stock_rows if row.stock == 0)

    # ---- time series (grouped in SQL)
    day_col = func.date(Order.created_at)
    revenue_rows = db.execute(
        select(day_col, func.sum(Order.total_amount))
        .where(Order.status == "paid", Order.created_at >= start)
        .group_by(day_col)
    ).all()
    order_rows = db.execute(
        select(day_col, func.count())
        .where(Order.status != "cancelled", Order.created_at >= start)
        .group_by(day_col)
    ).all()
    signup_col = func.date(User.created_at)
    signup_rows = db.execute(
        select(signup_col, func.count())
        .where(User.role == "customer", User.created_at >= start)
        .group_by(signup_col)
    ).all()

    # ---- top products and revenue by category (paid orders only)
    units = func.sum(OrderItem.quantity)
    top_rows = db.execute(
        select(Product.name, units)
        .select_from(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .join(Product, Product.id == OrderItem.product_id)
        .where(Order.status == "paid")
        .group_by(Product.id, Product.name)
        .order_by(desc(units))
        .limit(5)
    ).all()
    category_revenue = func.sum(OrderItem.quantity * OrderItem.unit_price)
    category_rows = db.execute(
        select(Category.name, category_revenue)
        .select_from(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .join(Product, Product.id == OrderItem.product_id)
        .join(Category, Category.id == Product.category_id)
        .where(Order.status == "paid")
        .group_by(Category.id, Category.name)
        .order_by(desc(category_revenue))
    ).all()

    logs = audit_service.list_logs(db, None, None, None, 1, 8)

    return {
        "kpis": {
            "revenue_total": revenue_total,
            "revenue_30d": revenue_30d,
            "revenue_growth_pct": growth,
            "orders_total": orders_total,
            "orders_today": orders_today or 0,
            "pending_orders": status_counts.get("pending", 0),
            "avg_order_value": revenue_total / paid_count if paid_count else 0.0,
            "customers_total": customers_total or 0,
            "new_customers_7d": new_customers_7d or 0,
            "active_products": active_products or 0,
            "low_stock": len(low_stock_rows),
            "out_of_stock": out_of_stock,
        },
        "revenue_by_day": _fill_days(revenue_rows),
        "orders_by_day": _fill_days(order_rows),
        "signups_by_day": _fill_days(signup_rows),
        "orders_by_status": [
            {"label": status, "value": float(n)} for status, n in status_rows
        ],
        "top_products": [
            {"label": name, "value": float(total)} for name, total in top_rows
        ],
        "revenue_by_category": [
            {"label": name, "value": float(total)} for name, total in category_rows
        ],
        "low_stock_items": [
            {"id": row.id, "name": row.name, "stock": row.stock}
            for row in low_stock_rows[:8]
        ],
        "recent_activity": [
            {
                "user_id": log.user_id,
                "action": log.action,
                "entity": log.entity,
                "entity_id": log.entity_id,
                "created_at": log.created_at.isoformat(timespec="seconds"),
            }
            for log in logs
        ],
    }
