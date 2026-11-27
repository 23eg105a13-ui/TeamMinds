from fastapi import APIRouter, HTTPException
from groq_utils import AIServiceError, call_groq
from models import CodeRequest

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
        return await call_groq(prompt, service_type="Test")
    except AIServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
