import base64
import os
import re
from urllib.parse import quote
import httpx
from fastapi import APIRouter, HTTPException
from groq_utils import AIServiceError, call_groq
from models import GitHubAnalysisResponse, GitHubRequest

github_router = APIRouter()

PRIORITY_BASENAMES = (
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "Dockerfile",
    "render.yaml",
    "main.py",
    "app.py",
    "server.py",
    "index.js",
    "index.ts",
    "App.tsx",
    "App.jsx",
)
IGNORED_DIR_PARTS = {"node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".git", ".next", "coverage"}
IGNORED_EXTENSIONS = (".lock", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".pdf", ".zip", ".db", ".sqlite", ".min.js", ".map", ".pyc")
MAX_KEY_FILES = 5
MAX_CHARS_PER_FILE = 1200


def _is_relevant_blob(path: str, size: int) -> bool:
    if size > 80_000:
        return False
    parts = path.split("/")
    if any(part in IGNORED_DIR_PARTS for part in parts[:-1]):
        return False
    lower = path.lower()
    if lower.endswith(IGNORED_EXTENSIONS):
        return False
    return True


def _priority_rank(path: str) -> tuple:
    basename = path.rsplit("/", 1)[-1]
    depth = path.count("/")
    if basename in PRIORITY_BASENAMES:
        return (0, PRIORITY_BASENAMES.index(basename), depth, len(path))
    if basename.lower().endswith((".py", ".ts", ".tsx", ".js", ".jsx", ".md")):
        return (1, depth, len(path), 0)
    return (2, depth, len(path), 0)


@github_router.post("/analyze", response_model=GitHubAnalysisResponse)
async def analyze_github(request: GitHubRequest):
    match = re.search(r"github\.com/([^/]+)/([^/?#]+)", request.repo_url.strip())
    if not match:
        raise HTTPException(status_code=400, detail="Invalid GitHub URL. Must contain owner/repo.")

    owner = match.group(1)
    repo = match.group(2).removesuffix(".git")
    repo_url = f"https://api.github.com/repos/{owner}/{repo}"
    contents_url = f"{repo_url}/contents"
    readme_url = f"{repo_url}/readme"

    headers = {
        "User-Agent": "CodeWorks-FastAPI-App",
        "Accept": "application/vnd.github.v3+json",
    }
    github_token = os.getenv("GITHUB_TOKEN", "").strip()
    if github_token:
        headers["Authorization"] = f"token {github_token}"

    async with httpx.AsyncClient(timeout=20.0) as client:
        repo_meta = {}
        meta_resp = await client.get(repo_url, headers=headers)
        if meta_resp.status_code == 200:
            repo_meta = meta_resp.json()
        elif meta_resp.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Repository not found. Ensure the URL is valid and the repository is public.",
            )

        default_branch = repo_meta.get("default_branch", "main")
        repo_description = (repo_meta.get("description") or "").strip()
        primary_language = (repo_meta.get("language") or "Unknown").strip()
        topics = repo_meta.get("topics") or []

        # Fetch recursive file tree so nested projects (e.g. monorepos or subfolders) are discovered accurately
        file_paths = []
        tree_url = f"{repo_url}/git/trees/{quote(default_branch, safe='')}?recursive=1"
        tree_resp = await client.get(tree_url, headers=headers)
        if tree_resp.status_code == 200:
            tree_data = tree_resp.json()
            for item in tree_data.get("tree", []):
                if item.get("type") == "blob":
                    p = item.get("path", "")
                    s = item.get("size", 0) or 0
                    if p and _is_relevant_blob(p, s):
                        file_paths.append(p)
        else:
            # Fallback to root contents listing
            resp = await client.get(contents_url, headers=headers)
            if resp.status_code != 200:
                raise HTTPException(
                    status_code=resp.status_code,
                    detail="Failed to fetch repository contents. Ensure it is a valid public repository.",
                )
            data = resp.json()
            if not isinstance(data, list):
                raise HTTPException(status_code=400, detail="Provided GitHub path is not a repository root.")
            file_paths = [item["name"] for item in data if isinstance(item, dict) and "name" in item]

        # Fetch README (root first, else shallowest README anywhere in the tree)
        readme_content = ""
        readme_resp = await client.get(readme_url, headers=headers)
        if readme_resp.status_code == 200:
            readme_data = readme_resp.json()
            if "content" in readme_data:
                try:
                    readme_content = base64.b64decode(readme_data["content"]).decode("utf-8", errors="replace")
                except Exception:
                    readme_content = ""
        else:
            readme_candidates = sorted(
                [p for p in file_paths if p.rsplit("/", 1)[-1].lower().startswith("readme")],
                key=lambda p: (p.count("/"), len(p)),
            )
            if readme_candidates:
                raw_readme_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{quote(default_branch, safe='')}/{quote(readme_candidates[0], safe='/')}"
                raw_resp = await client.get(raw_readme_url, headers={"User-Agent": "CodeWorks-FastAPI-App"})
                if raw_resp.status_code == 200:
                    readme_content = raw_resp.text

        # Sample key config & source files while keeping token usage bounded
        non_readme_files = [p for p in file_paths if not p.rsplit("/", 1)[-1].lower().startswith("readme")]
        non_readme_files.sort(key=_priority_rank)

        selected_snippets = []
        for path in non_readme_files[:MAX_KEY_FILES]:
            raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{quote(default_branch, safe='')}/{quote(path, safe='/')}"
            try:
                file_resp = await client.get(raw_url, headers={"User-Agent": "CodeWorks-FastAPI-App"})
                if file_resp.status_code == 200:
                    snippet = file_resp.text[:MAX_CHARS_PER_FILE]
                    selected_snippets.append(f"--- {path} ---\n{snippet}")
            except Exception:
                continue

    files_context = "\n\n".join(selected_snippets) if selected_snippets else "No source files sampled."

    prompt = f"""
    Analyze this GitHub repository: {request.repo_url}

    Repository Name: {owner}/{repo}
    GitHub Description: {repo_description or 'Not provided'}
    Primary Language: {primary_language}
    Topics: {', '.join(topics) if topics else 'None'}
    Discovered Project Files ({len(file_paths)} total, showing up to 80): {', '.join(file_paths[:80])}

    README Content (first 2200 chars):
    {readme_content[:2200] or 'No README found.'}

    Key Selected Files (truncated for token efficiency):
    {files_context}

    Provide a detailed JSON response based strictly on the repository contents above, with these exact keys:
    - health_score: int (0-100)
    - security_score: int (0-100)
    - performance_score: int (0-100)
    - maintainability_score: int (0-100)
    - summary: string (A clear, specific 3-5 sentence explanation of what this repository actually is, what problem it solves, its main features—such as AI code review/optimization, repository analysis, execution, etc. if present—and its tech stack, written in plain language for someone seeing the repo for the first time.)
    - code_analysis: string (Detailed technical analysis of the actual project architecture, detected frameworks/libraries, and code structure)
    - project_suggestions: [string] (List of 3-5 concrete improvements for the CURRENT code/structure)
    - feature_ideas: [string] (List of 3-5 new features that could be added to this project)
    """

    try:
        analysis_data = await call_groq(prompt, service_type="GitHub")

        return GitHubAnalysisResponse(
            health=int(analysis_data.get("health_score", 0)),
            issues=max(0, len(file_paths) // 4),
            categories={
                "security": int(analysis_data.get("security_score", 0)),
                "performance": int(analysis_data.get("performance_score", 0)),
                "maintainability": int(analysis_data.get("maintainability_score", 0)),
            },
            files=file_paths[:100],
            summary=str(analysis_data.get("summary", "")),
            code_analysis=str(analysis_data.get("code_analysis", "")),
            project_suggestions=list(analysis_data.get("project_suggestions", [])),
            feature_ideas=list(analysis_data.get("feature_ideas", [])),
        )
    except AIServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"GitHub analysis failed: {str(e)}")
