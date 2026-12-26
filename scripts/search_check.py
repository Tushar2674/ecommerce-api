import os

from langchain_chroma import Chroma
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from app.core.config import settings

os.environ["GOOGLE_API_KEY"] = settings.google_api_key

emb = GoogleGenerativeAIEmbeddings(model=settings.gemini_embed_model)
store = Chroma(
    collection_name="shop",
    embedding_function=emb,
    persist_directory=settings.chroma_dir,
)

for q in ["laptop for programming", "what is your return policy", "stylish sunglasses"]:
    print("\n==", q)
    for d in store.similarity_search(q, k=3):
        print(
            "-",
            d.metadata.get("name") or d.metadata.get("topic"),
            "|",
            d.metadata.get("price"),
        )

print("\n== laptops under 60000 (filtered)")
for d in store.similarity_search(
    "laptop", k=5, filter={"$and": [{"type": "product"}, {"price": {"$lt": 60000}}]}
):
    print("-", d.metadata["name"], "|", d.metadata["price"])
