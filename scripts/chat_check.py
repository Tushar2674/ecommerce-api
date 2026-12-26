import time

from app.services.rag.agent import ask

QUESTIONS = [
    "Best laptop under 60000 for programming?",
    "Compare the cheapest two laptops you have",
    "What is your return policy?",
    "Do you sell gaming consoles?",
    "Show me sunglasses under 2000",
]

for q in QUESTIONS:
    print("\nQ:", q)
    print("A:", ask(q))
    time.sleep(10)  # stay inside free-tier rate limits
