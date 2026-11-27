from fastapi import APIRouter, HTTPException
from execution_service import execute_isolated_code
from groq_utils import AIServiceError, call_groq
from models import CodeRequest, ValidationResponse, ValidationTestResult

validation_router = APIRouter()


def _build_test_program(source_code: str, test_code: str, language: str) -> str:
    """Combine target code with generated test assertions cleanly per language."""
    lang = language.lower().strip()
    if lang == "python":
        # Guard __main__ blocks in user code so importing/appending test assertions only tests functions/classes
        lines = []
        skip_main = False
        main_indent = 0
        for line in source_code.splitlines():
            stripped = line.lstrip()
            indent = len(line) - len(stripped)
            if stripped.startswith("if __name__") and "__main__" in stripped:
                skip_main = True
                main_indent = indent
                continue
            if skip_main:
                if stripped == "" or indent > main_indent:
                    continue
                skip_main = False
            lines.append(line)
        cleaned_source = "\n".join(lines).strip()
        return f"{cleaned_source}\n\n# --- Validation Test ---\n{test_code}\n"

    return f"{source_code}\n\n{test_code}\n"


@validation_router.post("", response_model=ValidationResponse)
async def validate_code(request: CodeRequest):
    # Obtain rewritten code if caller did not supply it directly (avoids duplicate AI calls when supplied)
    rewritten_code = (request.rewritten_code or "").strip()
    if not rewritten_code or rewritten_code.startswith("// Analyzing") or rewritten_code.startswith("// Failed"):
        rewrite_prompt = f"""
        Rewrite and optimize the following {request.language} code.
        Fix bugs, preserve public function/class names and behavior, improve performance, and follow best practices.

        Code:
        ```{request.language}
        {request.code}
        ```

        Provide strict JSON with keys:
        - rewritten_code: string
        - explanation: string
        - performance_gain: string
        - confidence_score: float (0-1)
        """
        try:
            rewrite_data = await call_groq(rewrite_prompt, service_type="Rewrite")
            rewritten_code = rewrite_data.get("rewritten_code", request.code)
        except AIServiceError as e:
            raise HTTPException(status_code=e.status_code, detail=e.message)

    # Generate executable unit tests using the secondary model (openai/gpt-oss-20b)
    test_prompt = f"""
    Generate 3 concise, self-contained executable unit test snippets for the following {request.language} code.
    Each test_code snippet will be appended directly after the code (with any `if __name__ == "__main__":` block removed) and executed in an isolated sandbox without external test packages.
    Keep each test_code short (1-5 lines) using plain assertions (or calling the main/entry function cleanly if it returns None).
    Do NOT import os, subprocess, sys, socket, or use eval/exec/open.

    Return valid JSON with key "tests" as an array of objects with keys:
    - "test_name": string
    - "test_code": string
    - "expected_result": string

    Original Code:
    {request.code}

    Rewritten Code:
    {rewritten_code}
    """

    try:
        test_data = await call_groq(test_prompt, service_type="Validation")
        tests = test_data.get("tests", [])
        if not isinstance(tests, list) or not tests:
            raise HTTPException(status_code=502, detail="AI validation did not return executable test cases.")

        results = []
        rewritten_passes = 0
        original_passes = 0

        for test in tests[:5]:
            test_name = str(test.get("test_name", "Test Case"))
            test_code = str(test.get("test_code", "")).strip()

            if not test_code:
                results.append(ValidationTestResult(
                    test_name=test_name,
                    original_status="FAIL",
                    rewritten_status="FAIL",
                    error_message="AI generated empty test code.",
                ))
                continue

            orig_program = _build_test_program(request.code, test_code, request.language)
            rew_program = _build_test_program(rewritten_code, test_code, request.language)

            orig_exec = execute_isolated_code(orig_program, request.language)
            rew_exec = execute_isolated_code(rew_program, request.language)

            orig_status = "PASS" if orig_exec.status == "success" else "FAIL"
            rew_status = "PASS" if rew_exec.status == "success" else "FAIL"

            if orig_status == "PASS":
                original_passes += 1
            if rew_status == "PASS":
                rewritten_passes += 1

            err_parts = []
            if orig_status == "FAIL" and orig_exec.error:
                err_parts.append(f"Original: {orig_exec.error.splitlines()[-1]}")
            if rew_status == "FAIL" and rew_exec.error:
                err_parts.append(f"Rewritten: {rew_exec.error.splitlines()[-1]}")
            error_msg = " | ".join(err_parts) if err_parts else "Executed and verified in isolated sandbox."

            results.append(ValidationTestResult(
                test_name=test_name,
                original_status=orig_status,
                rewritten_status=rew_status,
                error_message=error_msg,
            ))

        total_tests = len(results)
        rewritten_pct = (rewritten_passes / total_tests) * 100 if total_tests else 0.0
        original_pct = (original_passes / total_tests) * 100 if total_tests else 0.0
        delta_pct = rewritten_pct - original_pct

        return ValidationResponse(
            results=results,
            security_boost="AST + Env Isolated",
            performance_boost=f"{delta_pct:+.0f}% Pass Delta",
            reliability_score=f"{rewritten_pct:.0f}%",
            suggested_challenges=tests,
        )

    except AIServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
