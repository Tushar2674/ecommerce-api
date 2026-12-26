import os
import time

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from sqlalchemy import select

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.category import Category
from app.models.product import Product

os.environ["GOOGLE_API_KEY"] = settings.google_api_key

FAQ_TEXTS = [
    (
        "returns",
        "Shopyholic accepts returns within 7 days of delivery for unused items in original packaging. Refunds go to the original payment method within 5-7 business days.",
    ),
    (
        "shipping",
        "Orders ship within 2 business days. Delivery takes 3-7 days across India. Shipping is free on all orders.",
    ),
    (
        "payments",
        "We accept online payments through Razorpay (cards, UPI, netbanking) and Cash on Delivery.",
    ),
    (
        "cancellation",
        "Orders can be cancelled while they are still pending. Cancelled orders restore stock automatically.",
    ),
]


def product_to_document(p: Product, category_name: str) -> Document:
    specs = ", ".join(f"{k}: {v}" for k, v in (p.specs or {}).items())
    text = (
        f"{p.name}. Category: {category_name or 'n/a'}. "
        f"Price: Rs {p.price}. {p.description or ''} Specs: {specs}"
    )
    return Document(
        page_content=text,
        metadata={
            "type": "product",
            "product_id": p.id,
            "name": p.name,
            "price": float(p.price),
            "category": category_name or "",
        },
    )


def build_index() -> int:
    embeddings = GoogleGenerativeAIEmbeddings(model=settings.gemini_embed_model)
    store = Chroma(
        collection_name="shop",
        embedding_function=embeddings,
        persist_directory=settings.chroma_dir,
    )
    store.reset_collection()

    with SessionLocal() as db:
        categories = {c.id: c.name for c in db.scalars(select(Category)).all()}
        products = db.scalars(
            select(Product).where(Product.image_url.is_not(None))
        ).all()
        docs = [
            product_to_document(p, categories.get(p.category_id, "")) for p in products
        ]

    docs += [
        Document(page_content=t, metadata={"type": "faq", "topic": topic})
        for topic, t in FAQ_TEXTS
    ]

    # small batches keep us inside free-tier limits
    BATCH = 40  # stays under 100 requests/minute
    PAUSE = 35  # seconds between batches
    for i in range(0, len(docs), BATCH):
        batch = docs[i : i + BATCH]
        for attempt in range(5):
            try:
                store.add_documents(batch)
                break
            except Exception as e:
                if "RESOURCE_EXHAUSTED" in str(e) and attempt < 4:
                    print("rate limited, waiting 45s...")
                    time.sleep(45)
                else:
                    raise
        print(f"indexed {min(i + BATCH, len(docs))}/{len(docs)}")
        if i + BATCH < len(docs):
            time.sleep(PAUSE)
    return len(docs)


if __name__ == "__main__":
    print("indexed documents:", build_index())
