from fastapi import APIRouter, HTTPException
from groq_utils import AIServiceError, call_groq
from models import TranslateRequest, TranslateResponse

translate_router = APIRouter()


@translate_router.post("", response_model=TranslateResponse)
async def translate_code(request: TranslateRequest):
    prompt = f"""
    Translate the following code from {request.from_lang} to {request.to_lang}.
    Ensure the translated code is complete, idiomatic, and directly executable in a standard CLI/server runtime:
    - If target is javascript: target Node.js (do NOT use browser-only prompt() or alert(); for stdin use require('fs').readFileSync(0, 'utf-8').trim().split(/\\r?\\n/)).
    - If target is python: avoid external packages not in the standard library.

    Provide the output in strict JSON format with the following keys:
    - translated_code: string
    - explanation: string

    Code:
    {request.code}
    """

    try:
        data = await call_groq(prompt, service_type="Translate")
        return TranslateResponse(
            translated_code=str(data.get("translated_code", "")),
            explanation=str(data.get("explanation", "")),
        )
    except AIServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
