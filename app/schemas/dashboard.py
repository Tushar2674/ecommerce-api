from pydantic import BaseModel


class Kpis(BaseModel):
    revenue_total: float
    revenue_30d: float
    revenue_growth_pct: float | None
    orders_total: int
    orders_today: int
    pending_orders: int
    avg_order_value: float
    customers_total: int
    new_customers_7d: int
    active_products: int
    low_stock: int
    out_of_stock: int


class DayPoint(BaseModel):
    day: str
    value: float


class LabelValue(BaseModel):
    label: str
    value: float


class StockItem(BaseModel):
    id: int
    name: str
    stock: int


class ActivityItem(BaseModel):
    user_id: int | None
    action: str
    entity: str
    entity_id: int | None
    created_at: str


class DashboardOut(BaseModel):
    kpis: Kpis
    revenue_by_day: list[DayPoint]
    orders_by_day: list[DayPoint]
    signups_by_day: list[DayPoint]
    orders_by_status: list[LabelValue]
    top_products: list[LabelValue]
    revenue_by_category: list[LabelValue]
    low_stock_items: list[StockItem]
    recent_activity: list[ActivityItem]
