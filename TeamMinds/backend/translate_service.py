from fastapi import APIRouter, HTTPException
from models import TranslateRequest, TranslateResponse
import os
import json
from gemini_utils import call_gemini

translate_router = APIRouter()

@translate_router.post("")
async def translate_code(request: TranslateRequest):
    prompt = f"""
    Translate the following code from {request.from_lang} to {request.to_lang}.
    Provide the output in strict JSON format with the following keys:
    - translated_code: string
    - explanation: string
    
    Code:
    {request.code}
    """
    
    try:
        data = await call_gemini(prompt, service_type="Translate")
        return TranslateResponse(**data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
