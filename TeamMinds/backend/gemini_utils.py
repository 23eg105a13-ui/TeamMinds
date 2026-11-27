"""Backward-compatibility wrapper delegating legacy call_gemini calls to Groq."""

from groq_utils import AIServiceError, call_groq


async def call_gemini(prompt: str, service_type: str, response_mime_type: str = "application/json"):
    """Compatibility wrapper forwarding to centralized Groq integration."""
    return await call_groq(prompt=prompt, service_type=service_type, response_mime_type=response_mime_type)


__all__ = ["call_gemini", "AIServiceError"]
