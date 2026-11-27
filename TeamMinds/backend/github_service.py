import base64
import os
import re
import httpx
from fastapi import APIRouter, HTTPException
from groq_utils import AIServiceError, call_groq
from models import GitHubAnalysisResponse, GitHubRequest

github_router = APIRouter()

PRIORITY_FILES = (
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "Dockerfile",
    "main.py",
    "app.py",
    "server.py",
    "index.js",
    "index.ts",
    "App.tsx",
    "App.jsx",
)
IGNORED_EXTENSIONS = (".lock", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".pdf", ".zip", ".db", ".sqlite", ".min.js")
MAX_KEY_FILES = 4
MAX_CHARS_PER_FILE = 1200


@github_router.post("/analyze", response_model=GitHubAnalysisResponse)
async def analyze_github(request: GitHubRequest):
    match = re.search(r"github\.com/([^/]+)/([^/?#]+)", request.repo_url.strip())
    if not match:
        raise HTTPException(status_code=400, detail="Invalid GitHub URL. Must contain owner/repo.")

    owner = match.group(1)
    repo = match.group(2).removesuffix(".git")
    contents_url = f"https://api.github.com/repos/{owner}/{repo}/contents"
    readme_url = f"https://api.github.com/repos/{owner}/{repo}/readme"

    headers = {
        "User-Agent": "CodeWorks-FastAPI-App",
        "Accept": "application/vnd.github.v3+json",
    }
    github_token = os.getenv("GITHUB_TOKEN", "").strip()
    if github_token:
        headers["Authorization"] = f"token {github_token}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(contents_url, headers=headers)
        if resp.status_code != 200:
            raise HTTPException(
                status_code=resp.status_code,
                detail="Failed to fetch repository contents. Ensure it is a valid public repository.",
            )

        data = resp.json()
        if not isinstance(data, list):
            raise HTTPException(status_code=400, detail="Provided GitHub path is not a repository root.")

        file_list = [item["name"] for item in data if isinstance(item, dict) and "name" in item]

        # Fetch README (bounded)
        readme_content = ""
        readme_resp = await client.get(readme_url, headers=headers)
        if readme_resp.status_code == 200:
            readme_data = readme_resp.json()
            if "content" in readme_data:
                try:
                    readme_content = base64.b64decode(readme_data["content"]).decode("utf-8", errors="replace")
                except Exception:
                    readme_content = ""

        # Select relevant small files to provide real structural context while controlling tokens
        candidate_items = [
            item for item in data
            if isinstance(item, dict)
            and item.get("type") == "file"
            and item.get("size", 0) <= 50_000
            and not item.get("name", "").lower().endswith(IGNORED_EXTENSIONS)
        ]
        candidate_items.sort(
            key=lambda item: (
                0 if item["name"] in PRIORITY_FILES else 1,
                PRIORITY_FILES.index(item["name"]) if item["name"] in PRIORITY_FILES else 999,
                item.get("size", 0),
            )
        )

        selected_snippets = []
        for item in candidate_items[:MAX_KEY_FILES]:
            download_url = item.get("download_url")
            if not download_url:
                continue
            try:
                file_resp = await client.get(download_url, headers=headers)
                if file_resp.status_code == 200:
                    snippet = file_resp.text[:MAX_CHARS_PER_FILE]
                    selected_snippets.append(f"--- {item['name']} ---\n{snippet}")
            except Exception:
                continue

    files_context = "\n\n".join(selected_snippets) if selected_snippets else "No source files sampled."

    prompt = f"""
    Analyze this GitHub repository: {request.repo_url}

    Project Name: {repo}
    Top-level entries: {', '.join(file_list[:60])}

    README Content (first 1800 chars):
    {readme_content[:1800]}

    Key Selected Files (truncated for token efficiency):
    {files_context}

    Provide a detailed JSON response with these exact keys:
    - health_score: int (0-100)
    - security_score: int (0-100)
    - performance_score: int (0-100)
    - maintainability_score: int (0-100)
    - summary: string (Brief overview of the project)
    - code_analysis: string (Detailed technical analysis of the project structure and primary tech stack)
    - project_suggestions: [string] (List of 3-5 improvements for the CURRENT code/structure)
    - feature_ideas: [string] (List of 3-5 new features that could be added to this project)
    """

    try:
        analysis_data = await call_groq(prompt, service_type="GitHub")

        return GitHubAnalysisResponse(
            health=int(analysis_data.get("health_score", 0)),
            issues=max(0, len(file_list) // 2),
            categories={
                "security": int(analysis_data.get("security_score", 0)),
                "performance": int(analysis_data.get("performance_score", 0)),
                "maintainability": int(analysis_data.get("maintainability_score", 0)),
            },
            files=file_list,
            summary=str(analysis_data.get("summary", "")),
            code_analysis=str(analysis_data.get("code_analysis", "")),
            project_suggestions=list(analysis_data.get("project_suggestions", [])),
            feature_ideas=list(analysis_data.get("feature_ideas", [])),
        )
    except AIServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"GitHub analysis failed: {str(e)}")
