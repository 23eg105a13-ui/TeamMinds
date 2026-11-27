import os
from dotenv import load_dotenv
from groq import Groq

load_dotenv()
api_key = os.getenv("GROQ_API_KEY", "").strip()
model_name = os.getenv("GROQ_PRIMARY_MODEL", "openai/gpt-oss-120b").strip()
base_url = os.getenv("GROQ_BASE_URL", "https://api.groq.com").strip().rstrip("/")
if base_url.endswith("/openai/v1"):
    base_url = base_url[: -len("/openai/v1")]

if not api_key:
    raise RuntimeError("GROQ_API_KEY is not set in environment.")

client = Groq(api_key=api_key, base_url=base_url or "https://api.groq.com", timeout=30.0)
try:
    response = client.chat.completions.create(
        model=model_name,
        messages=[{"role": "user", "content": "Hello, say 'Ready'"}],
    )
    print(f"Response: {response.choices[0].message.content}")
except Exception as e:
    print(f"Error: {e}")
