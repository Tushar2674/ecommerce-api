import os

from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

from app.core.config import settings

os.environ["GOOGLE_API_KEY"] = settings.google_api_key

llm = ChatGoogleGenerativeAI(model=settings.gemini_chat_model)
print(llm.invoke("Say hello in five words.").content)

emb = GoogleGenerativeAIEmbeddings(model=settings.gemini_embed_model)
vec = emb.embed_query("gaming laptop under 60000")
print("embedding length:", len(vec))
