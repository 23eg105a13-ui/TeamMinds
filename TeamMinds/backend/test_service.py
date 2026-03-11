from fastapi import APIRouter, HTTPException
from models import CodeRequest
import os
import json
from gemini_utils import call_gemini

test_router = APIRouter()

@test_router.post("")
async def generate_tests(request: CodeRequest):
    prompt = f"""
    Generate 5 comprehensive unit tests for the following {request.language} code.
    Format the output as a JSON object with a 'tests' key.
    Each test should include:
    - name: Descriptive name (e.g., 'Edge Case: Empty Input')
    - description: What it tests
    - platform_suggestion: A specific similar problem from LeetCode, CodeChef, CodingBat, or HackerRank (Name + Link)
    - input: Sample input
    - expected: Expected output
    
    Code:
    {request.code}
    """
    
    try:
        return await call_gemini(prompt, service_type="Test")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
