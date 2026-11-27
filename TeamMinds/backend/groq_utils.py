import asyncio
import hashlib
import json
import logging
import os
import random
import time
from typing import Any, Dict, Optional, Tuple

import groq
from groq import AsyncGroq

logger = logging.getLogger(__name__)

DEFAULT_GROQ_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_PRIMARY_MODEL = "openai/gpt-oss-120b"
DEFAULT_SECONDARY_MODEL = "openai/gpt-oss-20b"
MAX_PROMPT_CHARS = 28000
MAX_RETRIES = 3
CACHE_TTL_SECONDS = 600
CACHE_MAX_ENTRIES = 128

# Required keys per JSON service to catch malformed/incomplete model outputs early
REQUIRED_KEYS_BY_SERVICE: Dict[str, Tuple[str, ...]] = {
    "Review": ("critical_issues", "high_issues", "medium_issues", "low_issues", "improvement_summary"),
    "Rewrite": ("rewritten_code", "explanation"),
    "Optimization": ("rewritten_code", "explanation"),
    "Test": ("tests",),
    "Validation": ("tests",),
    "Translate": ("translated_code",),
    "GitHub": ("health_score", "security_score", "performance_score", "maintainability_score", "summary"),
}

# Simple bounded TTL cache: {(service_type, model, mime_type, prompt_hash): (expires_at, parsed_result)}
_RESPONSE_CACHE: Dict[Tuple[str, str, str, str], Tuple[float, Any]] = {}
_USAGE_TOTALS: Dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "requests": 0}


class AIServiceError(Exception):
    """Structured error surfaced to FastAPI routes when Groq AI calls fail."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _get_groq_sdk_base_url() -> str:
    """
    Groq's Python SDK appends '/openai/v1/...' to base_url automatically.
    Normalize GROQ_BASE_URL so both 'https://api.groq.com' and 'https://api.groq.com/openai/v1' work.
    """
    raw = os.getenv("GROQ_BASE_URL", DEFAULT_GROQ_BASE_URL).strip().rstrip("/")
    if raw.endswith("/openai/v1"):
        raw = raw[: -len("/openai/v1")]
    return raw or "https://api.groq.com"


def get_model_for_service(service_type: str) -> str:
    """Resolve feature-specific model from environment configuration."""
    primary = os.getenv("GROQ_PRIMARY_MODEL", DEFAULT_PRIMARY_MODEL).strip() or DEFAULT_PRIMARY_MODEL
    secondary = os.getenv("GROQ_SECONDARY_MODEL", DEFAULT_SECONDARY_MODEL).strip() or DEFAULT_SECONDARY_MODEL

    env_override_key = f"GROQ_MODEL_{service_type.upper()}"
    override = os.getenv(env_override_key, "").strip()
    if override:
        return override

    allocation = {
        "Review": primary,
        "Rewrite": primary,
        "Optimization": primary,
        "GitHub": primary,
        "Test": secondary,
        "Validation": secondary,
        "Translate": secondary,
    }
    return allocation.get(service_type, primary)


def _strip_json_fences(text: str) -> str:
    """Strip markdown code fences if a model wraps JSON in backticks."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _parse_and_validate_json(text: str, service_type: str) -> Dict[str, Any]:
    cleaned = _strip_json_fences(text)
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object from AI provider.")

    required_keys = REQUIRED_KEYS_BY_SERVICE.get(service_type, ())
    missing = [k for k in required_keys if k not in data]
    if missing:
        raise ValueError(f"AI JSON response missing required keys for {service_type}: {', '.join(missing)}")
    return data


def _sanitize_error_message(exc: Exception) -> str:
    """Ensure API credentials are never echoed in logs or client errors."""
    msg = str(exc)
    key = os.getenv("GROQ_API_KEY", "").strip()
    if key and key in msg:
        msg = msg.replace(key, "[REDACTED]")
    return msg


def _truncate_prompt(prompt: str) -> str:
    if len(prompt) <= MAX_PROMPT_CHARS:
        return prompt
    logger.warning("Prompt length %d exceeds cap %d; truncating to control token usage.", len(prompt), MAX_PROMPT_CHARS)
    return prompt[:MAX_PROMPT_CHARS] + "\n\n[Truncated for token limit]"


def _get_cached_response(cache_key: Tuple[str, str, str, str]) -> Optional[Any]:
    entry = _RESPONSE_CACHE.get(cache_key)
    if not entry:
        return None
    expires_at, value = entry
    if time.monotonic() > expires_at:
        _RESPONSE_CACHE.pop(cache_key, None)
        return None
    return value


def _set_cached_response(cache_key: Tuple[str, str, str, str], value: Any) -> None:
    if len(_RESPONSE_CACHE) >= CACHE_MAX_ENTRIES:
        oldest_key = next(iter(_RESPONSE_CACHE))
        _RESPONSE_CACHE.pop(oldest_key, None)
    _RESPONSE_CACHE[cache_key] = (time.monotonic() + CACHE_TTL_SECONDS, value)


def get_usage_stats() -> Dict[str, int]:
    """Return cumulative token usage tracked in this process."""
    return dict(_USAGE_TOTALS)


async def call_groq(
    prompt: str,
    service_type: str,
    response_mime_type: str = "application/json",
) -> Any:
    """
    Centralized asynchronous Groq API caller with feature-based model routing,
    timeouts, rate-limit handling, exponential backoff retries, and JSON validation.
    Never returns fake/simulated data on failure.
    """
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key or api_key == "your_groq_api_key":
        raise AIServiceError(503, "AI service is not configured. Please set GROQ_API_KEY in the backend environment.")

    model_name = get_model_for_service(service_type)
    bounded_prompt = _truncate_prompt(prompt)
    prompt_hash = hashlib.sha256(bounded_prompt.encode("utf-8")).hexdigest()
    cache_key = (service_type, model_name, response_mime_type, prompt_hash)

    cached = _get_cached_response(cache_key)
    if cached is not None:
        logger.info("Groq cache hit for %s (%s).", service_type, model_name)
        return cached

    try:
        timeout_seconds = float(os.getenv("GROQ_TIMEOUT_SECONDS", "45"))
    except ValueError:
        timeout_seconds = 45.0

    client = AsyncGroq(
        api_key=api_key,
        base_url=_get_groq_sdk_base_url(),
        timeout=timeout_seconds,
        max_retries=0,  # Managed explicitly below with exponential backoff
    )

    messages = []
    request_kwargs: Dict[str, Any] = {
        "model": model_name,
        "temperature": 0.2,
        "max_completion_tokens": 4096,
    }
    if response_mime_type == "application/json":
        messages.append({
            "role": "system",
            "content": (
                "You are an expert software engineering assistant. "
                "Respond with a single valid JSON object only, without markdown fences or surrounding text."
            ),
        })
        request_kwargs["response_format"] = {"type": "json_object"}
    messages.append({"role": "user", "content": bounded_prompt})
    request_kwargs["messages"] = messages

    last_error: Optional[AIServiceError] = None

    for attempt in range(MAX_RETRIES):
        try:
            logger.info("Calling Groq model=%s service=%s attempt=%d/%d", model_name, service_type, attempt + 1, MAX_RETRIES)
            completion = await client.chat.completions.create(**request_kwargs)

            if getattr(completion, "usage", None):
                p_tok = getattr(completion.usage, "prompt_tokens", 0) or 0
                c_tok = getattr(completion.usage, "completion_tokens", 0) or 0
                t_tok = getattr(completion.usage, "total_tokens", 0) or (p_tok + c_tok)
                _USAGE_TOTALS["prompt_tokens"] += p_tok
                _USAGE_TOTALS["completion_tokens"] += c_tok
                _USAGE_TOTALS["total_tokens"] += t_tok
                _USAGE_TOTALS["requests"] += 1
                logger.info(
                    "Groq usage service=%s model=%s prompt_tokens=%d completion_tokens=%d total_tokens=%d",
                    service_type,
                    model_name,
                    p_tok,
                    c_tok,
                    t_tok,
                )

            text_result = completion.choices[0].message.content if completion.choices else None
            if not text_result or not text_result.strip():
                raise ValueError("Empty response received from Groq API.")

            parsed = _parse_and_validate_json(text_result, service_type) if response_mime_type == "application/json" else text_result
            _set_cached_response(cache_key, parsed)
            return parsed

        except groq.AuthenticationError as e:
            logger.error("Groq authentication error for %s: %s", service_type, _sanitize_error_message(e))
            raise AIServiceError(401, "AI provider authentication failed. Please verify GROQ_API_KEY.")

        except groq.RateLimitError as e:
            logger.warning("Groq rate limit (429) on %s attempt %d: %s", service_type, attempt + 1, _sanitize_error_message(e))
            last_error = AIServiceError(429, "AI provider rate limit exceeded (429). Please retry shortly.")
            retry_after = None
            if getattr(e, "response", None) is not None:
                raw_ra = e.response.headers.get("retry-after")
                try:
                    retry_after = float(raw_ra) if raw_ra else None
                except ValueError:
                    retry_after = None
            if attempt < MAX_RETRIES - 1:
                delay = retry_after if retry_after is not None else (1.5 * (2 ** attempt) + random.uniform(0, 0.5))
                await asyncio.sleep(min(delay, 15.0))
                continue

        except groq.APITimeoutError as e:
            logger.warning("Groq timeout on %s attempt %d: %s", service_type, attempt + 1, _sanitize_error_message(e))
            last_error = AIServiceError(504, "AI provider request timed out. Please try again.")
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(1.0 * (2 ** attempt))
                continue

        except (groq.APIConnectionError, groq.InternalServerError) as e:
            logger.warning("Groq transient error on %s attempt %d: %s", service_type, attempt + 1, _sanitize_error_message(e))
            last_error = AIServiceError(503, "AI provider is temporarily unavailable. Please try again.")
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(1.0 * (2 ** attempt))
                continue

        except groq.APIStatusError as e:
            status_code = getattr(e, "status_code", 502) or 502
            safe_msg = _sanitize_error_message(e)
            logger.error("Groq API status error (%s) on %s: %s", status_code, service_type, safe_msg)
            if status_code == 400 and "json_validate_failed" in safe_msg and "response_format" in request_kwargs:
                logger.warning("Retrying %s without strict response_format after json_validate_failed.", service_type)
                request_kwargs.pop("response_format", None)
                last_error = AIServiceError(502, "AI provider could not format a valid JSON response.")
                if attempt < MAX_RETRIES - 1:
                    await asyncio.sleep(0.5 * (2 ** attempt))
                    continue
            if status_code >= 500 and attempt < MAX_RETRIES - 1:
                last_error = AIServiceError(502, f"AI provider error ({status_code}).")
                await asyncio.sleep(1.0 * (2 ** attempt))
                continue
            raise AIServiceError(
                status_code if 400 <= status_code < 600 else 502,
                "AI provider rejected the request or failed to produce valid output. Please try again.",
            )

        except (json.JSONDecodeError, ValueError) as e:
            logger.warning("Malformed Groq response for %s attempt %d: %s", service_type, attempt + 1, _sanitize_error_message(e))
            last_error = AIServiceError(502, f"AI provider returned a malformed response: {str(e)}")
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(0.5 * (2 ** attempt))
                continue

        except Exception as e:
            safe_msg = _sanitize_error_message(e)
            logger.error("Unexpected Groq integration error for %s: %s", service_type, safe_msg)
            raise AIServiceError(500, f"Unexpected AI service error: {safe_msg}")

    raise last_error or AIServiceError(502, "AI service failed after retries.")
