# Shopyholic: E-commerce platform with an AI shopping assistant

![CI](https://github.com/Tushar2674/ecommerce-api/actions/workflows/ci.yml/badge.svg)

A full-stack online store built around a FastAPI backend: email-OTP login, Razorpay payments, an admin area
with audit logs, and a RAG shopping assistant (Gemini + LangChain + LangGraph) that answers questions
about products, policies and the customer's own orders.

**Live demo:** https://shopyholic.duckdns.org (runs on AWS free-plan credits until June 2027; payments are in Razorpay test mode)
**Demo video:** _add link here_

| Home | Product page |
|---|---|
| ![Home](docs/home.png) | ![Product](docs/product.png) |

| AI assistant | Admin dashboard (demo data) |
|---|---|
| ![Assistant](docs/chat.png) | ![Dashboard](docs/dashboard.png) |

| Admin audit log | |
|---|---|
| ![Audit log](docs/audit.png) | |

## Features

**Store**
- Storefront with product images, specs, search, category and price filters, sorting and pagination
- Cart, checkout and order history; order cancellation returns stock
- Orders are placed in one transaction with row locking, so stock can never go negative

**Login and payments**
- Passwordless login with a 6-digit email code (Brevo): hashed with HMAC, 10-minute expiry, attempt and request limits
- Password login with JWT and bcrypt is also available
- Razorpay online payments (test mode) with server-side signature verification, plus Cash on Delivery
- Payment confirmation by both the browser callback and a signed webhook; the update is idempotent
- Role-based access control (customer vs admin), with the role read from the database on every request

**Admin**
- Dashboard: revenue, orders, customers, average order value and stock KPIs, with charts for revenue and orders per day, orders by status, top products, revenue by category and new customers; totals are computed in SQL, not in Python
- Product and category management
- Audit log of who logged in and who changed what (orders, products, payments)

> **Demo data:** the live dashboard is filled with generated demo customers and orders (`scripts/seed_demo_orders.py`, emails `demo.*@example.com`) so the charts have something to show. Remove them any time with `python -m scripts.seed_demo_orders --clear`.

**AI shopping assistant**
- Answers product questions, compares products, explains store policies, and shows the logged-in customer's own order status
- Grounded in the shop's own data: if the catalog has no match, it says so instead of inventing a product
- Stays on topic: refuses unrelated requests and attempts to override its rules

## AI assistant: how it works

```mermaid
flowchart LR
    Q[Customer question] --> AG[LangGraph agent<br/>Gemini]
    AG --> T1[search_products<br/>semantic search + category and price filters]
    AG --> T2[get_store_policy]
    AG --> T3[compare_products]
    AG --> T4[my_orders<br/>bound to the logged-in user]
    T1 --> CH[(Chroma vector index)]
    T2 --> CH
    T3 --> DB[(MySQL)]
    T4 --> DB
    I[Ingest script] -->|Gemini embeddings| CH
    DB --> I
```

- **Retrieval:** product records and FAQ/policy text are embedded with Gemini embeddings and stored in Chroma, with price and category kept as metadata so queries like "laptop under 60000" use a real filter, not just similarity.
- **Agent:** a LangGraph tool-calling agent decides which tool to use. Its rules say to answer only from tool results.
- **Security:** the order tool receives the user id from the server (from the JWT). The model cannot choose or change it, so one customer cannot read another's orders. The tool is read-only.
- **Reliability:** the chat endpoint is rate limited, and Gemini errors (for example free-tier 429/503) become a friendly "try again" message and are logged.
- **Evaluation:** a 20-question test set (`scripts/eval_rag.py`) covering budget filters, comparisons, policies, "we don't sell that" cases, off-topic and prompt-override attempts, and logged-out order questions. Result: **20/20 passed**. The checks are keyword and price-budget assertions, so they catch wrong or invented items but not every wording problem.

## Architecture

```mermaid
flowchart LR
    U[Browser] -->|HTTPS| C[Caddy]
    C -->|/| W[Web app<br/>FastAPI + Jinja2 + HTMX]
    C -->|/api| A[REST API<br/>FastAPI]
    W -->|httpx| A
    A --> DB[(MySQL)]
    A --> R[(Redis cache)]
    A --> RZ[Razorpay]
    A --> BR[Brevo email]
    A --> AG[LangGraph agent]
    AG --> CH[(Chroma)]
    AG --> GM[Gemini API]
```

Inside the API, routers only handle HTTP, services hold the business rules (stock checks, locking, audit logging, OTP, payments),
Pydantic schemas are the API contract, and SQLAlchemy models are the database shape. The web app is a separate service that talks to the API over HTTP.

## Tech stack

FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, MySQL 8, Redis, PyJWT, bcrypt, slowapi, Jinja2, HTMX,
LangChain, LangGraph, ChromaDB, Gemini API, Razorpay, Brevo, pytest, ruff, Docker Compose, Caddy,
GitHub Actions, AWS EC2, Locust.

## Run it locally

```bash
git clone https://github.com/Tushar2674/ecommerce-api.git
cd ecommerce-api
cp .env.example .env            # then fill in the values (see below)
docker compose up -d db redis   # MySQL and Redis
pip install -r requirements.txt
alembic upgrade head
python seed_products.py         # sample catalog (DummyJSON)
python -m scripts.seed_more_products   # more products with pictures
python -m scripts.seed_demo_orders     # optional: demo customers and orders for the dashboard
python -m app.services.rag.ingest   # build the assistant's index (needs GOOGLE_API_KEY)

uvicorn app.main:app --reload --port 8000          # API, docs at /docs
cd web && pip install -r requirements.txt
uvicorn app.main:app --reload --port 3000          # website
```

Environment values: `GOOGLE_API_KEY` for the assistant, `BREVO_API_KEY` for emails (without it the login code is printed in the API log),
`RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` for payments, and `SESSION_SECRET` for the website.
<!-- VERIFY on a fresh clone before publishing: every command above must work exactly as written. -->

Production runs with `docker-compose.prod.yml` (db, api, web, redis, caddy) on an AWS EC2 instance.
After products change, re-run the ingest command inside the api container to refresh the assistant's index.

## Design decisions

- **Money is DECIMAL, never float.** Floats cannot represent most decimal prices exactly.
- **`unit_price` is copied into each order line.** Changing a product's price later must not rewrite past orders.
- **Orders lock product rows with `SELECT ... FOR UPDATE`**, always in ascending product id, which prevents deadlocks between orders that share products.
- **The audit log is written in the same transaction as the change.** Either both happen or neither does.
- **Payment confirmation is idempotent.** The browser callback and the webhook can both arrive; the order is marked paid once. A payment that arrives for an already-cancelled order is flagged in the audit log instead of being lost.
- **Login codes are stored hashed**, compared in constant time, and expire; the error message is the same whether the code is wrong or expired.
- **Redis is optional.** Cache keys include a version number bumped on every product or stock change, and a circuit breaker stops the API from waiting on Redis when it is down.
- **Soft delete** keeps old orders pointing at real products.
- **401 vs 403:** 401 means "who are you?", 403 means "you are known but not allowed".

## Testing

```bash
pytest
ruff check . && ruff format --check .
```

Tests run against a separate `ecommerce_test` database. They cover auth and RBAC, and a concurrency test where many threads buy the
last units at the same time and stock never goes below zero. CI runs ruff and pytest on every push against a MySQL service container.
The assistant has its own evaluation script (`python -m scripts.eval_rag`).

## Load test results

Locust, single uvicorn process on a laptop, MySQL in Docker, rate limiting disabled for the test.
Numbers are from one run each, so treat them as indicative. These were measured on the API before the storefront, payment and assistant features were added.

**Order placement** (50 users, all buying the same product, so every order queues on one row lock):

| Requests | Failures | Throughput | Median | p95 | p99 |
|---|---|---|---|---|---|
| 1,372 | 0 | 23 orders/s | 410 ms | 1,300 ms | 2,100 ms |

**Consistency:** after the run, the product's stock had dropped by exactly 1,387, and `order_items`
for that product contained 1,387 lines totalling 1,387 units. No lost updates, no overselling.

**Password hashing:** with 20 users signing up at once, register had a median of 1.2 s and login 0.67 s.
That is bcrypt's deliberate cost. Login is also rate limited to 5 per minute.

**Product list caching:** at 50 users (~125 requests/s, capped by the test's own think time) median latency was
61 ms without Redis and 63 ms with it. No measurable benefit at this load, so the cache is kept optional.

## Limitations and next steps

- Payments run in Razorpay test mode only
- The assistant uses the Gemini free tier, so heavy traffic can hit rate limits; it has no memory between messages
- The assistant's index is rebuilt by a manual command when products change
- Product images are set by URL; there is no image upload yet
- Online-payment orders that are never paid keep their stock reserved until cancelled (a scheduled cleanup job is the fix)
- One server and one database; no horizontal scaling tested
- Cash on Delivery orders stay "pending", so they are not counted as revenue (a "mark COD as paid" admin action is the next step)
- Dashboard revenue is grouped by order date, not payment date