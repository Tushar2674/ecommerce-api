import asyncio
import math
import os
from decimal import Decimal
from typing import Annotated
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

API_URL = os.getenv("API_URL", "http://localhost:8000")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
COOKIE_NAME = "access_token"
SESSION_SECRET = os.getenv("SESSION_SECRET", "dev-only-change-me")
PAGE_SIZE = 12

app = FastAPI(title="Shopyholic Web")
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    https_only=COOKIE_SECURE,
    same_site="lax",
)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


# ---------- helpers ----------


def api_headers(request: Request, token: str | None = None) -> dict:
    """Headers for calls to the API: the visitor's IP (for rate limiting) and the token."""
    headers = {}
    if request.client:
        headers["X-Forwarded-For"] = request.client.host
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


async def get_user(request: Request) -> dict | None:
    """Ask the API who the cookie's token belongs to. None means logged out."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=5) as client:
            resp = await client.get("/auth/me", headers=api_headers(request, token))
    except httpx.HTTPError:
        return None
    return resp.json() if resp.status_code == 200 else None


async def render(
    request: Request, name: str, context: dict | None = None, status_code: int = 200
):
    """Render a full page with the user, cart count and any flash message available."""
    ctx = dict(context or {})
    ctx["user"] = await get_user(request)
    ctx["cart_count"] = sum(get_cart(request).values())
    ctx["flash"] = request.session.pop("flash", None)
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def safe_next(value: str) -> str:
    """Only allow redirects to paths on this site (blocks open-redirect tricks)."""
    if value.startswith("/") and not value.startswith("//"):
        return value
    return "/shop"


def set_login_cookie(response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        path="/",
    )


async def login_user(request: Request, email: str, password: str):
    """Log in through the API. Returns (token, error_message)."""
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.post(
                "/auth/login",
                data={"username": email, "password": password},
                headers=api_headers(request),
            )
    except httpx.HTTPError:
        return None, "The server is unavailable. Please try again."
    if resp.status_code == 200:
        return resp.json()["access_token"], None
    if resp.status_code == 429:
        return None, "Too many attempts. Please wait a minute and try again."
    if resp.status_code in (400, 401):
        return None, "Incorrect email or password."
    return None, "Something went wrong. Please try again."


# ---------- pages ----------


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    categories, featured = [], []
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            cat_resp = await client.get("/categories", headers=api_headers(request))
            prod_resp = await client.get(
                "/products",
                params={"sort": "price_desc", "page": 1, "size": 8},
                headers=api_headers(request),
            )
        if cat_resp.status_code == 200:
            categories = cat_resp.json()
        if prod_resp.status_code == 200:
            featured = prod_resp.json()["items"]
    except httpx.HTTPError:
        pass  # show the page without the sections rather than failing
    context = {
        "categories": categories,
        "featured": featured,
        "cat_names": {c["id"]: c["name"] for c in categories},
    }
    return await render(request, "home.html", context)


@app.get("/status", response_class=HTMLResponse)
async def status(request: Request):
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=5) as client:
            resp = await client.get("/health/db")
        ok = resp.status_code == 200 and resp.json().get("db") == "ok"
    except httpx.HTTPError:
        ok = False
    return templates.TemplateResponse(request, "partials/status.html", {"ok": ok})


@app.get("/shop", response_class=HTMLResponse)
async def shop(
    request: Request,
    q: str = "",
    category_id: str = "",
    min_price: str = "",
    max_price: str = "",
    sort: str = "newest",
    page: Annotated[int, Query(ge=1)] = 1,
):
    filters = {
        "q": q.strip(),
        "category_id": category_id.strip(),
        "min_price": min_price.strip(),
        "max_price": max_price.strip(),
        "sort": sort,
    }
    filters = {k: v for k, v in filters.items() if v}

    params = {"sort": sort, "page": page, "size": PAGE_SIZE}
    if "q" in filters:
        params["search"] = filters["q"]
    if "category_id" in filters:
        params["category_id"] = filters["category_id"]
    if "min_price" in filters:
        params["min_price"] = filters["min_price"]
    if "max_price" in filters:
        params["max_price"] = filters["max_price"]

    data = {"items": [], "total": 0, "page": page, "size": PAGE_SIZE}
    categories = []
    error = None
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.get(
                "/products", params=params, headers=api_headers(request)
            )
            cat_resp = await client.get("/categories", headers=api_headers(request))
        resp.raise_for_status()
        data = resp.json()
        if cat_resp.status_code == 200:
            categories = cat_resp.json()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 422:
            error = "Those filters are not valid. Please check them."
        else:
            error = "The shop is unavailable right now."
    except httpx.HTTPError:
        error = "The shop is unavailable right now."

    context = {
        "items": data["items"],
        "total": data["total"],
        "page": data["page"],
        "pages": max(1, math.ceil(data["total"] / data["size"])),
        "error": error,
        "q": q,
        "category_id": category_id,
        "min_price": min_price,
        "max_price": max_price,
        "sort": sort,
        "qs": urlencode(filters),
        "categories": categories,
        "cat_names": {c["id"]: c["name"] for c in categories},
    }

    is_htmx = request.headers.get("HX-Request") == "true"
    is_restore = request.headers.get("HX-History-Restore-Request") == "true"
    if is_htmx and not is_restore:
        # Live search: return only the product list (no user lookup needed).
        return templates.TemplateResponse(
            request, "partials/product_list.html", context
        )
    return await render(request, "shop.html", context)


@app.get("/product/{product_id}", response_class=HTMLResponse)
async def product_detail(request: Request, product_id: int):
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.get(
                f"/products/{product_id}", headers=api_headers(request)
            )
            if resp.status_code != 200 or not resp.json()["is_active"]:
                flash(request, "error", "That product is not available.")
                return RedirectResponse("/shop", status_code=303)
            product = resp.json()
            cat_resp = await client.get("/categories", headers=api_headers(request))
            related_resp = await client.get(
                "/products",
                params={"category_id": product["category_id"], "size": 5},
                headers=api_headers(request),
            )
    except httpx.HTTPError:
        flash(request, "error", "The shop is unavailable right now.")
        return RedirectResponse("/shop", status_code=303)

    categories = cat_resp.json() if cat_resp.status_code == 200 else []
    related = []
    if related_resp.status_code == 200:
        related = [p for p in related_resp.json()["items"] if p["id"] != product_id][:4]
    context = {
        "p": product,
        "related": related,
        "cat_names": {c["id"]: c["name"] for c in categories},
    }
    return await render(request, "product.html", context)


# ---------- authentication ----------


@app.get("/login", response_class=HTMLResponse)
async def login_page(
    request: Request, next_url: Annotated[str, Query(alias="next")] = "/shop"
):
    return await render(
        request, "login.html", {"next_url": next_url, "error": None, "email": ""}
    )


@app.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
    next_url: Annotated[str, Form(alias="next")] = "/shop",
):
    token, error = await login_user(request, email.strip(), password)
    if error:
        return await render(
            request,
            "login.html",
            {"next_url": next_url, "error": error, "email": email},
            status_code=400,
        )
    response = RedirectResponse(safe_next(next_url), status_code=303)
    set_login_cookie(response, token)
    return response


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return await render(request, "register.html", {"error": None, "email": ""})


@app.post("/register", response_class=HTMLResponse)
async def register_submit(
    request: Request,
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
):
    email = email.strip()
    error = None
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.post(
                "/auth/register",
                json={"email": email, "password": password},
                headers=api_headers(request),
            )
        if resp.status_code == 201:
            token, error = await login_user(request, email, password)
            if token:
                response = RedirectResponse("/shop", status_code=303)
                set_login_cookie(response, token)
                return response
        elif resp.status_code == 409:
            error = "That email is already registered."
        elif resp.status_code == 422:
            error = "Enter a valid email and a password of 8 to 72 characters."
        else:
            error = "Something went wrong. Please try again."
    except httpx.HTTPError:
        error = "The server is unavailable. Please try again."
    return await render(
        request, "register.html", {"error": error, "email": email}, status_code=400
    )


@app.get("/login/otp", response_class=HTMLResponse)
async def otp_request_page(
    request: Request, next_url: Annotated[str, Query(alias="next")] = "/shop"
):
    return await render(
        request, "otp_request.html", {"next_url": next_url, "error": None, "email": ""}
    )


@app.post("/login/otp", response_class=HTMLResponse)
async def otp_request_submit(
    request: Request,
    email: Annotated[str, Form()],
    next_url: Annotated[str, Form(alias="next")] = "/shop",
):
    email = email.strip()
    error = None
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=15) as client:
            resp = await client.post(
                "/auth/otp/request",
                json={"email": email},
                headers=api_headers(request),
            )
        if resp.status_code == 202:
            request.session["otp_email"] = email
            return RedirectResponse(
                f"/login/otp/verify?{urlencode({'next': safe_next(next_url)})}",
                status_code=303,
            )
        if resp.status_code == 422:
            error = "Please enter a valid email address."
        elif resp.status_code == 429:
            error = "Too many requests. Please wait a few minutes and try again."
        else:
            error = api_error(resp, "Could not send the code. Please try again.")
    except httpx.HTTPError:
        error = "The server is unavailable. Please try again."
    return await render(
        request,
        "otp_request.html",
        {"next_url": next_url, "error": error, "email": email},
        status_code=400,
    )


@app.get("/login/otp/verify", response_class=HTMLResponse)
async def otp_verify_page(
    request: Request, next_url: Annotated[str, Query(alias="next")] = "/shop"
):
    email = request.session.get("otp_email")
    if not email:
        return RedirectResponse("/login/otp", status_code=303)
    return await render(
        request,
        "otp_verify.html",
        {"next_url": next_url, "error": None, "email": email},
    )


@app.post("/login/otp/verify", response_class=HTMLResponse)
async def otp_verify_submit(
    request: Request,
    code: Annotated[str, Form()],
    next_url: Annotated[str, Form(alias="next")] = "/shop",
):
    email = request.session.get("otp_email")
    if not email:
        return RedirectResponse("/login/otp", status_code=303)
    error = None
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=15) as client:
            resp = await client.post(
                "/auth/otp/verify",
                json={"email": email, "code": code.strip()},
                headers=api_headers(request),
            )
        if resp.status_code == 200:
            request.session.pop("otp_email", None)
            response = RedirectResponse(safe_next(next_url), status_code=303)
            set_login_cookie(response, resp.json()["access_token"])
            return response
        if resp.status_code == 422:
            error = "Enter the 6-digit code from your email."
        elif resp.status_code == 429:
            error = "Too many attempts. Please wait a minute and try again."
        else:
            error = api_error(resp, "Invalid or expired code.")
    except httpx.HTTPError:
        error = "The server is unavailable. Please try again."
    return await render(
        request,
        "otp_verify.html",
        {"next_url": next_url, "error": error, "email": email},
        status_code=400,
    )


@app.post("/logout")
async def logout():
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


# ---------- cart (kept in the signed session cookie) ----------


def get_cart(request: Request) -> dict:
    return dict(request.session.get("cart", {}))


def save_cart(request: Request, cart: dict) -> None:
    request.session["cart"] = cart


def flash(request: Request, kind: str, text: str) -> None:
    """A one-time message shown on the next page."""
    request.session["flash"] = {"kind": kind, "text": text}


def api_error(resp: httpx.Response, default: str) -> str:
    try:
        detail = resp.json().get("detail")
    except ValueError:
        return default
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        parts = []
        for e in detail:
            field = ".".join(str(p) for p in e.get("loc", [])[1:])
            parts.append(f"{field}: {e.get('msg')}" if field else str(e.get("msg")))
        return "; ".join(parts) or default
    return default


async def load_cart(request: Request):
    """Fetch current product details for everything in the cart."""
    cart = get_cart(request)
    items = []
    total = Decimal(0)
    if cart:
        ids = list(cart)
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            responses = await asyncio.gather(
                *[
                    client.get(f"/products/{pid}", headers=api_headers(request))
                    for pid in ids
                ],
                return_exceptions=True,
            )
        for pid, resp in zip(ids, responses, strict=True):
            if isinstance(resp, Exception) or resp.status_code != 200:
                cart.pop(pid, None)
                continue
            product = resp.json()
            if not product["is_active"]:
                cart.pop(pid, None)
                continue
            line = Decimal(str(product["price"])) * cart[pid]
            items.append({"product": product, "qty": cart[pid], "line": line})
            total += line
        save_cart(request, cart)
    return items, total


async def cart_fragment(request: Request, error: str | None = None):
    items, total = await load_cart(request)
    context = {
        "items": items,
        "total": total,
        "error": error,
        "cart_count": sum(get_cart(request).values()),
        "oob": True,
    }
    return templates.TemplateResponse(request, "partials/cart_table.html", context)


@app.post("/cart/add", response_class=HTMLResponse)
async def cart_add(
    request: Request,
    product_id: Annotated[int, Form()],
    quantity: Annotated[int, Form()] = 1,
):
    cart = get_cart(request)
    key = str(product_id)
    cart[key] = min(cart.get(key, 0) + max(quantity, 1), 100)
    save_cart(request, cart)
    context = {"product_id": product_id, "count": sum(cart.values())}
    return templates.TemplateResponse(request, "partials/add_button.html", context)


@app.get("/cart", response_class=HTMLResponse)
async def cart_page(request: Request):
    items, total = await load_cart(request)
    return await render(
        request, "cart.html", {"items": items, "total": total, "error": None}
    )


@app.post("/cart/update", response_class=HTMLResponse)
async def cart_update(
    request: Request,
    product_id: Annotated[int, Form()],
    quantity: Annotated[int, Form()],
):
    cart = get_cart(request)
    key = str(product_id)
    if quantity <= 0:
        cart.pop(key, None)
    elif key in cart:
        cart[key] = min(quantity, 100)
    save_cart(request, cart)
    return await cart_fragment(request)


@app.post("/cart/remove", response_class=HTMLResponse)
async def cart_remove(request: Request, product_id: Annotated[int, Form()]):
    cart = get_cart(request)
    cart.pop(str(product_id), None)
    save_cart(request, cart)
    return await cart_fragment(request)


# ---------- checkout and orders ----------


@app.post("/checkout")
async def checkout(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if not token or await get_user(request) is None:
        flash(request, "error", "Please log in to place your order.")
        return RedirectResponse("/login?next=/cart", status_code=303)

    cart = get_cart(request)
    if not cart:
        return RedirectResponse("/cart", status_code=303)

    payload = {
        "items": [
            {"product_id": int(pid), "quantity": qty} for pid, qty in cart.items()
        ]
    }
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=15) as client:
            resp = await client.post(
                "/orders", json=payload, headers=api_headers(request, token)
            )
    except httpx.HTTPError:
        flash(request, "error", "The server is unavailable. Please try again.")
        return RedirectResponse("/cart", status_code=303)

    if resp.status_code == 201:
        save_cart(request, {})
        return RedirectResponse(f"/pay/{resp.json()['id']}", status_code=303)

    flash(
        request,
        "error",
        api_error(resp, "Could not place your order. Please try again."),
    )
    return RedirectResponse("/cart", status_code=303)


@app.get("/orders", response_class=HTMLResponse)
async def orders_page(request: Request, page: Annotated[int, Query(ge=1)] = 1):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/login?next=/orders", status_code=303)

    size = 5
    orders = []
    names = {}
    error = None
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.get(
                "/orders",
                params={"page": page, "size": size},
                headers=api_headers(request, token),
            )
            if resp.status_code == 401:
                return RedirectResponse("/login?next=/orders", status_code=303)
            resp.raise_for_status()
            orders = resp.json()
            ids = sorted({item["product_id"] for o in orders for item in o["items"]})
            product_resps = await asyncio.gather(
                *[
                    client.get(f"/products/{i}", headers=api_headers(request))
                    for i in ids
                ],
                return_exceptions=True,
            )
        for i, r in zip(ids, product_resps, strict=True):
            if not isinstance(r, Exception) and r.status_code == 200:
                names[i] = r.json()["name"]
    except httpx.HTTPError:
        error = "Could not load your orders right now."

    context = {
        "orders": orders,
        "names": names,
        "page": page,
        "has_next": len(orders) == size,
        "error": error,
    }
    return await render(request, "orders.html", context)


@app.post("/orders/{order_id}/cancel")
async def cancel_order(request: Request, order_id: int):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/login?next=/orders", status_code=303)
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.patch(
                f"/orders/{order_id}/cancel", headers=api_headers(request, token)
            )
    except httpx.HTTPError:
        flash(request, "error", "The server is unavailable. Please try again.")
        return RedirectResponse("/orders", status_code=303)

    if resp.status_code == 200:
        flash(request, "ok", f"Order #{order_id} was cancelled.")
    else:
        flash(request, "error", api_error(resp, "Could not cancel this order."))
    return RedirectResponse("/orders", status_code=303)


# ---------- payment ----------


async def get_my_order(request: Request, token: str, order_id: int):
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.get(
                "/orders",
                params={"page": 1, "size": 50},
                headers=api_headers(request, token),
            )
        if resp.status_code == 200:
            return next((o for o in resp.json() if o["id"] == order_id), None)
    except httpx.HTTPError:
        pass
    return None


@app.get("/pay/{order_id}", response_class=HTMLResponse)
async def pay_page(request: Request, order_id: int):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse(f"/login?next=/pay/{order_id}", status_code=303)
    order = await get_my_order(request, token, order_id)
    if order is None or order["status"] != "pending":
        flash(request, "error", "That order is not waiting for payment.")
        return RedirectResponse("/orders", status_code=303)
    return await render(request, "pay.html", {"order": order})


@app.get("/pay/{order_id}/online", response_class=HTMLResponse)
async def pay_online(request: Request, order_id: int):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse(f"/login?next=/pay/{order_id}", status_code=303)
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=20) as client:
            resp = await client.post(
                "/payments/razorpay/create",
                json={"order_id": order_id},
                headers=api_headers(request, token),
            )
    except httpx.HTTPError:
        flash(request, "error", "The server is unavailable. Please try again.")
        return RedirectResponse(f"/pay/{order_id}", status_code=303)
    if resp.status_code != 200:
        flash(request, "error", api_error(resp, "Could not start the payment."))
        return RedirectResponse(f"/pay/{order_id}", status_code=303)
    return await render(request, "pay_online.html", resp.json())


@app.post("/pay/{order_id}/verify")
async def pay_verify(
    request: Request,
    order_id: int,
    razorpay_order_id: Annotated[str, Form()],
    razorpay_payment_id: Annotated[str, Form()],
    razorpay_signature: Annotated[str, Form()],
):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/login?next=/orders", status_code=303)
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=15) as client:
            resp = await client.post(
                "/payments/razorpay/verify",
                json={
                    "razorpay_order_id": razorpay_order_id,
                    "razorpay_payment_id": razorpay_payment_id,
                    "razorpay_signature": razorpay_signature,
                },
                headers=api_headers(request, token),
            )
    except httpx.HTTPError:
        flash(
            request,
            "error",
            "Payment received but we could not confirm it yet. Check your orders shortly.",
        )
        return RedirectResponse("/orders", status_code=303)
    if resp.status_code == 200:
        flash(request, "ok", f"Payment successful. Order #{order_id} is confirmed.")
    else:
        flash(request, "error", api_error(resp, "Payment could not be verified."))
    return RedirectResponse("/orders", status_code=303)


@app.post("/pay/{order_id}/cod")
async def pay_cod(request: Request, order_id: int):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return RedirectResponse("/login?next=/orders", status_code=303)
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.post(
                "/payments/cod",
                json={"order_id": order_id},
                headers=api_headers(request, token),
            )
    except httpx.HTTPError:
        flash(request, "error", "The server is unavailable. Please try again.")
        return RedirectResponse(f"/pay/{order_id}", status_code=303)
    if resp.status_code == 200:
        flash(request, "ok", f"Order #{order_id} placed. Pay cash on delivery.")
        return RedirectResponse("/orders", status_code=303)
    flash(request, "error", api_error(resp, "Could not place the order."))
    return RedirectResponse(f"/pay/{order_id}", status_code=303)


# ---------- admin ----------


async def admin_guard(request: Request):
    """Returns (token, redirect). A redirect is returned when the visitor is not an admin."""
    user = await get_user(request)
    if user is None:
        flash(request, "error", "Please log in as an admin.")
        return None, RedirectResponse(
            f"/login?next={request.url.path}", status_code=303
        )
    if user.get("role") != "admin":
        flash(request, "error", "Admins only.")
        return None, RedirectResponse("/", status_code=303)
    return request.cookies.get(COOKIE_NAME), None


async def load_categories(request: Request) -> list:
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.get("/categories", headers=api_headers(request))
    except httpx.HTTPError:
        return []
    return resp.json() if resp.status_code == 200 else []


def product_payload(name, description, price, stock, category_id, image_url=""):
    try:
        payload = {
            "name": name.strip(),
            "description": description.strip() or None,
            "price": price.strip(),
            "stock": int(stock or 0),
            "category_id": int(category_id),
            "image_url": image_url.strip() or None,
        }
    except ValueError:
        return None, "Stock and category must be whole numbers."
    return payload, None


@app.get("/admin")
async def admin_home():
    return RedirectResponse("/admin/dashboard", status_code=303)


@app.get("/admin/products", response_class=HTMLResponse)
async def admin_products(request: Request, page: Annotated[int, Query(ge=1)] = 1):
    token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    size = 15
    data = {"items": [], "total": 0, "page": page, "size": size}
    error = None
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.get(
                "/admin/products",
                params={"page": page, "size": size},
                headers=api_headers(request, token),
            )
        resp.raise_for_status()
        data = resp.json()
    except httpx.HTTPError:
        error = "Could not load products."
    categories = await load_categories(request)
    context = {
        "tab": "products",
        "items": data["items"],
        "page": page,
        "error": error,
        "pages": max(1, math.ceil(data["total"] / size)),
        "cat_names": {c["id"]: c["name"] for c in categories},
    }
    return await render(request, "admin/products.html", context)


@app.get("/admin/products/new", response_class=HTMLResponse)
async def admin_product_new(request: Request):
    _token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    values = {
        "name": "",
        "description": "",
        "price": "",
        "stock": "0",
        "category_id": "",
        "image_url": "",
    }
    context = {
        "tab": "products",
        "mode": "new",
        "values": values,
        "error": None,
        "categories": await load_categories(request),
    }
    return await render(request, "admin/product_form.html", context)


@app.post("/admin/products/new", response_class=HTMLResponse)
async def admin_product_create(
    request: Request,
    name: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    price: Annotated[str, Form()] = "",
    stock: Annotated[str, Form()] = "0",
    category_id: Annotated[str, Form()] = "",
):
    token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    values = {
        "name": name,
        "description": description,
        "price": price,
        "stock": stock,
        "category_id": category_id,
    }
    payload, error = product_payload(name, description, price, stock, category_id)
    if payload:
        try:
            async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
                resp = await client.post(
                    "/products", json=payload, headers=api_headers(request, token)
                )
            if resp.status_code == 201:
                flash(request, "ok", f"Product '{payload['name']}' created.")
                return RedirectResponse("/admin/products", status_code=303)
            error = api_error(resp, "Could not create the product.")
        except httpx.HTTPError:
            error = "The server is unavailable. Please try again."
    context = {
        "tab": "products",
        "mode": "new",
        "values": values,
        "error": error,
        "categories": await load_categories(request),
    }
    return await render(request, "admin/product_form.html", context, status_code=400)


@app.get("/admin/products/{product_id}/edit", response_class=HTMLResponse)
async def admin_product_edit(request: Request, product_id: int):
    token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.get(
                f"/admin/products/{product_id}", headers=api_headers(request, token)
            )
    except httpx.HTTPError:
        resp = None
    if resp is None or resp.status_code != 200:
        flash(request, "error", "Product not found.")
        return RedirectResponse("/admin/products", status_code=303)
    p = resp.json()
    values = {
        "name": p["name"],
        "description": p["description"] or "",
        "price": p["price"],
        "stock": p["stock"],
        "category_id": p["category_id"],
        "is_active": p["is_active"],
        "image_url": p.get("image_url") or "",
    }
    context = {
        "tab": "products",
        "mode": "edit",
        "product_id": product_id,
        "values": values,
        "error": None,
        "categories": await load_categories(request),
    }
    return await render(request, "admin/product_form.html", context)


@app.post("/admin/products/{product_id}/edit", response_class=HTMLResponse)
async def admin_product_update(
    request: Request,
    product_id: int,
    name: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    price: Annotated[str, Form()] = "",
    stock: Annotated[str, Form()] = "0",
    category_id: Annotated[str, Form()] = "",
    is_active: Annotated[str, Form()] = "",
):
    token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    values = {
        "name": name,
        "description": description,
        "price": price,
        "stock": stock,
        "category_id": category_id,
        "is_active": bool(is_active),
    }
    payload, error = product_payload(name, description, price, stock, category_id)
    if payload:
        # The API's update model needs every field, so we always send all of them.
        payload["description"] = payload["description"] or ""
        payload["is_active"] = bool(is_active)
        try:
            async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
                current = await client.get(
                    f"/admin/products/{product_id}",
                    headers=api_headers(request, token),
                )
                payload["specs"] = (
                    current.json().get("specs") if current.status_code == 200 else None
                )
                resp = await client.put(
                    f"/products/{product_id}",
                    json=payload,
                    headers=api_headers(request, token),
                )
            if resp.status_code == 200:
                flash(request, "ok", f"Product #{product_id} updated.")
                return RedirectResponse("/admin/products", status_code=303)
            error = api_error(resp, "Could not update the product.")
        except httpx.HTTPError:
            error = "The server is unavailable. Please try again."
    context = {
        "tab": "products",
        "mode": "edit",
        "product_id": product_id,
        "values": values,
        "error": error,
        "categories": await load_categories(request),
    }
    return await render(request, "admin/product_form.html", context, status_code=400)


@app.post("/admin/products/{product_id}/delete")
async def admin_product_delete(request: Request, product_id: int):
    token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.delete(
                f"/products/{product_id}", headers=api_headers(request, token)
            )
        if resp.status_code == 204:
            flash(request, "ok", f"Product #{product_id} deleted.")
        else:
            flash(request, "error", api_error(resp, "Could not delete the product."))
    except httpx.HTTPError:
        flash(request, "error", "The server is unavailable. Please try again.")
    return RedirectResponse("/admin/products", status_code=303)


@app.get("/admin/categories", response_class=HTMLResponse)
async def admin_categories(request: Request):
    _token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    categories = await load_categories(request)
    return await render(
        request,
        "admin/categories.html",
        {"tab": "categories", "categories": categories},
    )


@app.post("/admin/categories")
async def admin_category_create(
    request: Request,
    name: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
):
    token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    payload = {"name": name.strip(), "description": description.strip() or None}
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.post(
                "/categories", json=payload, headers=api_headers(request, token)
            )
        if resp.status_code == 201:
            flash(request, "ok", f"Category '{payload['name']}' created.")
        else:
            flash(request, "error", api_error(resp, "Could not create the category."))
    except httpx.HTTPError:
        flash(request, "error", "The server is unavailable. Please try again.")
    return RedirectResponse("/admin/categories", status_code=303)


@app.get("/admin/audit", response_class=HTMLResponse)
async def admin_audit(
    request: Request,
    entity: str = "",
    entity_id: str = "",
    user_id: str = "",
    page: Annotated[int, Query(ge=1)] = 1,
):
    token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    size = 25
    filters = {
        k: v.strip()
        for k, v in {
            "entity": entity,
            "entity_id": entity_id,
            "user_id": user_id,
        }.items()
        if v.strip()
    }
    logs = []
    error = None
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.get(
                "/admin/audit-logs",
                params={**filters, "page": page, "size": size},
                headers=api_headers(request, token),
            )
        if resp.status_code == 200:
            logs = resp.json()
        elif resp.status_code == 422:
            error = "Entity ID and user ID must be numbers."
        else:
            error = api_error(resp, "Could not load the audit log.")
    except httpx.HTTPError:
        error = "The server is unavailable. Please try again."
    context = {
        "tab": "audit",
        "logs": logs,
        "error": error,
        "page": page,
        "has_next": len(logs) == size,
        "qs": urlencode(filters),
        "entity": entity,
        "entity_id": entity_id,
        "user_id": user_id,
    }
    return await render(request, "admin/audit.html", context)


@app.post("/admin/products/{product_id}/toggle")
async def admin_product_toggle(request: Request, product_id: int):
    token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as client:
            resp = await client.get(
                f"/admin/products/{product_id}", headers=api_headers(request, token)
            )
            if resp.status_code != 200:
                flash(request, "error", "Product not found.")
                return RedirectResponse("/admin/products", status_code=303)
            p = resp.json()
            payload = {
                "name": p["name"],
                "description": p["description"] or "",
                "price": p["price"],
                "stock": p["stock"],
                "category_id": p["category_id"],
                "is_active": not p["is_active"],
                "image_url": p.get("image_url"),
                "specs": p.get("specs"),
            }
            put = await client.put(
                f"/products/{product_id}",
                json=payload,
                headers=api_headers(request, token),
            )
        if put.status_code == 200:
            state = "activated" if payload["is_active"] else "deactivated"
            flash(request, "ok", f"Product #{product_id} {state}.")
        else:
            flash(request, "error", api_error(put, "Could not update the product."))
    except httpx.HTTPError:
        flash(request, "error", "The server is unavailable. Please try again.")
    return RedirectResponse("/admin/products", status_code=303)


@app.get("/admin/dashboard", response_class=HTMLResponse)
async def admin_dashboard(request: Request):
    token, redirect = await admin_guard(request)
    if redirect:
        return redirect
    data, error = None, None
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=20) as client:
            resp = await client.get(
                "/admin/dashboard", headers=api_headers(request, token)
            )
        if resp.status_code == 200:
            data = resp.json()
        else:
            error = api_error(resp, "Could not load the dashboard.")
    except httpx.HTTPError:
        error = "The server is unavailable. Please try again."
    return await render(
        request,
        "admin/dashboard.html",
        {"tab": "dashboard", "data": data, "error": error},
    )


@app.get("/profile", response_class=HTMLResponse)
async def profile(request: Request):
    if await get_user(request) is None:
        flash(request, "error", "Please log in to view your profile.")
        return RedirectResponse("/login?next=/profile", status_code=303)
    return await render(request, "profile.html")


# ---------- shopping assistant ----------


@app.post("/chat")
async def chat(request: Request):
    try:
        body = await request.json()
        message = str(body.get("message", "")).strip()[:500]
    except ValueError:
        return JSONResponse({"error": "Bad request."}, status_code=400)
    if not message:
        return JSONResponse({"error": "Please type a question."}, status_code=400)
    try:
        async with httpx.AsyncClient(base_url=API_URL, timeout=45) as client:
            resp = await client.post(
                "/chat",
                json={"message": message},
                headers=api_headers(request, request.cookies.get(COOKIE_NAME)),
            )
    except httpx.HTTPError:
        return JSONResponse(
            {"error": "The assistant is unavailable right now."}, status_code=503
        )
    if resp.status_code == 200:
        return JSONResponse({"answer": resp.json()["answer"]})
    if resp.status_code == 429:
        return JSONResponse(
            {"error": "You're asking too fast. Please wait a minute."}, status_code=429
        )
    return JSONResponse(
        {"error": api_error(resp, "The assistant is busy. Please try again.")},
        status_code=503,
    )
