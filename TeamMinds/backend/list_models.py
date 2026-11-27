import os
from dotenv import load_dotenv
from groq import Groq

load_dotenv()
api_key = os.getenv("GROQ_API_KEY", "").strip()
base_url = os.getenv("GROQ_BASE_URL", "https://api.groq.com").strip().rstrip("/")
if base_url.endswith("/openai/v1"):
    base_url = base_url[: -len("/openai/v1")]

if not api_key:
    raise RuntimeError("GROQ_API_KEY is not set in environment.")

client = Groq(api_key=api_key, base_url=base_url or "https://api.groq.com", timeout=30.0)
models = client.models.list()

with open("models_list.txt", "w", encoding="utf-8") as f:
    f.write("Available Groq models:\n")
    for m in models.data:
        f.write(f"- {m.id} (owned_by={m.owned_by})\n")

print("Done writing to models_list.txt")
