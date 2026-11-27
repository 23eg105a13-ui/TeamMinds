import json
from urllib.parse import quote_plus
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
from groq_utils import AIServiceError, call_groq
from models import Analysis, CodeRequest, ReviewResponse

review_router = APIRouter()


def _infer_platform(link: str, platform: str) -> str:
    p = (platform or "").strip()
    if p:
        return p
    lower = (link or "").lower()
    if "leetcode.com" in lower:
        return "LeetCode"
    if "hackerrank.com" in lower:
        return "HackerRank"
    if "codechef.com" in lower:
        return "CodeChef"
    return "Practice"


def _build_platform_search_link(name: str, platform: str) -> str:
    q = quote_plus(name)
    p = platform.lower()
    if "hackerrank" in p:
        return f"https://www.hackerrank.com/challenges?query={q}"
    if "codechef" in p:
        return f"https://www.codechef.com/practice?search={q}"
    return f"https://leetcode.com/problemset/?search={q}"


def _normalize_challenges(raw_challenges) -> list:
    if not isinstance(raw_challenges, list):
        return []
    normalized = []
    for item in raw_challenges:
        if isinstance(item, str) and item.strip():
            name = item.strip()
            normalized.append({
                "name": name,
                "platform": "LeetCode",
                "link": _build_platform_search_link(name, "LeetCode"),
            })
        elif isinstance(item, dict):
            name = str(item.get("name") or item.get("title") or "").strip()
            if not name:
                continue
            raw_link = str(item.get("link") or item.get("url") or "").strip()
            platform = _infer_platform(raw_link, str(item.get("platform") or ""))
            link = raw_link if raw_link.startswith(("http://", "https://")) else _build_platform_search_link(name, platform)
            normalized.append({
                "name": name,
                "platform": platform,
                "link": link,
            })
    return normalized


@review_router.post("", response_model=ReviewResponse)
async def review_code(request: CodeRequest, db: Session = Depends(get_db)):
    prompt = f"""
    Analyze this {request.language} code.
    Provide a detailed JSON response with these exact keys:
    - critical_issues: []
    - high_issues: []
    - medium_issues: []
    - low_issues: []
    - improvement_summary: string
    - confidence_score: float (0-1)
    - security_score: float (0-1)
    - performance_score: float (0-1)
    - quality_score: float (0-1)
    - time_complexity: string (Big-O notation)
    - space_complexity: string (Big-O notation)
    - resource_impact: string (Describe RAM/CPU impact briefly)
    - suggested_challenges: array of 3 to 4 objects {{ "name": "string", "link": "url", "platform": "LeetCode" | "HackerRank" | "CodeChef" }}
      ALWAYS include 3 to 4 similar coding practice problems from LeetCode, HackerRank, and CodeChef that match the algorithm, data structure, or problem pattern in the code.
      If you are not 100% sure of a direct problem URL, provide the platform's search URL for that exact problem name.
    - fixed_code: string (optional)

    Code:
    {request.code}
    """

    try:
        data = await call_groq(prompt, service_type="Review")

        normalized = {
            "critical_issues": [str(x) for x in data.get("critical_issues", [])],
            "high_issues": [str(x) for x in data.get("high_issues", [])],
            "medium_issues": [str(x) for x in data.get("medium_issues", [])],
            "low_issues": [str(x) for x in data.get("low_issues", [])],
            "improvement_summary": str(data.get("improvement_summary", "")),
            "confidence_score": float(data.get("confidence_score", 0.5)),
            "security_score": float(data.get("security_score", 0.5)),
            "performance_score": float(data.get("performance_score", 0.5)),
            "quality_score": float(data.get("quality_score", 0.5)),
            "time_complexity": str(data.get("time_complexity", "Unknown")),
            "space_complexity": str(data.get("space_complexity", "Unknown")),
            "resource_impact": str(data.get("resource_impact", "Low")),
            "suggested_challenges": _normalize_challenges(data.get("suggested_challenges", [])),
            "fixed_code": data.get("fixed_code"),
        }

        analysis = Analysis(
            code=request.code,
            language=request.language,
            analysis_type="Review",
            result_json=json.dumps(normalized),
            summary=normalized["improvement_summary"],
            confidence_score=normalized["confidence_score"],
            security_score=normalized["security_score"],
            performance_score=normalized["performance_score"],
            quality_score=normalized["quality_score"],
            time_complexity=normalized["time_complexity"],
            space_complexity=normalized["space_complexity"],
            resource_impact=normalized["resource_impact"],
            suggested_challenges=json.dumps(normalized["suggested_challenges"]),
        )
        db.add(analysis)
        db.commit()

        return ReviewResponse(**normalized)

    except AIServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
