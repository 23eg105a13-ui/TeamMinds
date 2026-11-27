import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
from groq_utils import AIServiceError, call_groq
from models import Analysis, CodeRequest, RewriteResponse

rewrite_router = APIRouter()


async def _run_rewrite(request: CodeRequest, db: Session, service_type: str) -> RewriteResponse:
    prompt = f"""
    Rewrite and optimize the following {request.language} code.
    Fix bugs, improve performance, and follow best practices.

    Code:
    ```{request.language}
    {request.code}
    ```

    Provide the output in strict JSON format with the following keys:
    - rewritten_code: string
    - explanation: string
    - performance_gain: string (e.g. "+25%")
    - confidence_score: float (0-1)

    Do not include any text outside the JSON object.
    """

    try:
        data = await call_groq(prompt, service_type=service_type)
        normalized = {
            "rewritten_code": str(data.get("rewritten_code", "")),
            "explanation": str(data.get("explanation", "")),
            "performance_gain": str(data.get("performance_gain", "N/A")),
            "confidence_score": float(data.get("confidence_score", 0.0)),
        }

        db_analysis = Analysis(
            code=request.code,
            language=request.language,
            analysis_type=service_type,
            result_json=json.dumps(normalized),
            summary=normalized["explanation"],
            confidence_score=normalized["confidence_score"],
            performance_score=0.7,
        )
        db.add(db_analysis)
        db.commit()

        return RewriteResponse(**normalized)

    except AIServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@rewrite_router.post("", response_model=RewriteResponse)
async def rewrite_code(request: CodeRequest, db: Session = Depends(get_db)):
    return await _run_rewrite(request, db, service_type="Rewrite")


@rewrite_router.post("/optimize", response_model=RewriteResponse)
async def optimize_code(request: CodeRequest, db: Session = Depends(get_db)):
    return await _run_rewrite(request, db, service_type="Optimization")
