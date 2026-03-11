from fastapi import APIRouter, HTTPException, Depends
from models import CodeRequest, RewriteResponse, Analysis
from database import get_db
from sqlalchemy.orm import Session
import os
import json
from gemini_utils import call_gemini

rewrite_router = APIRouter()

@rewrite_router.post("")
async def rewrite_code(request: CodeRequest, db: Session = Depends(get_db)):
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
        data = await call_gemini(prompt, service_type="Rewrite")
        
        # Save to DB
        db_analysis = Analysis(
            code=request.code,
            language=request.language,
            analysis_type="Rewrite",
            result_json=json.dumps(data),
            summary=data.get("explanation", ""),
            confidence_score=data.get("confidence_score", 0.0),
            performance_score=0.7 # Mock placeholder for specific score
        )
        db.add(db_analysis)
        db.commit()
            
        return RewriteResponse(**data)

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
