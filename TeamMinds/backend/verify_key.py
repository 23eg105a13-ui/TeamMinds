import os
from dotenv import load_dotenv
from groq import Groq


def _sdk_base_url() -> str:
    raw = os.getenv("GROQ_BASE_URL", "https://api.groq.com").strip().rstrip("/")
    if raw.endswith("/openai/v1"):
        raw = raw[: -len("/openai/v1")]
    return raw or "https://api.groq.com"


def test_key():
    load_dotenv()
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    primary_model = os.getenv("GROQ_PRIMARY_MODEL", "openai/gpt-oss-120b").strip()
    secondary_model = os.getenv("GROQ_SECONDARY_MODEL", "openai/gpt-oss-20b").strip()

    if not api_key:
        print("Error: GROQ_API_KEY not found in environment.")
        return

    masked = f"{api_key[:6]}...{api_key[-4:]}" if len(api_key) > 10 else "[SET]"
    print(f"Testing Groq key: {masked}")
    client = Groq(api_key=api_key, base_url=_sdk_base_url(), timeout=30.0)

    for label, model_name in (("Primary", primary_model), ("Secondary", secondary_model)):
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": "Say Ready"}],
            )
            content = response.choices[0].message.content if response.choices else ""
            print(f"SUCCESS [{label} - {model_name}]: {content}")
        except Exception as e:
            print(f"FAILURE [{label} - {model_name}]: {str(e)}")


if __name__ == "__main__":
    test_key()
