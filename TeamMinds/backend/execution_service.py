import ast
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional

from fastapi import APIRouter
from models import ExecRequest, ExecResponse

execution_router = APIRouter()

MAX_CODE_CHARS = 50_000
MAX_STDIN_CHARS = 10_000
MAX_OUTPUT_CHARS = 32_768
MAX_MEMORY_BYTES = 256 * 1024 * 1024  # 256 MB per sandboxed execution (Windows Job / POSIX data limit)
COMPILE_TIMEOUT_SECONDS = 25
RUN_TIMEOUT_SECONDS = 8

# Defense-in-depth AST check for Python (never relied on as the sole security boundary;
# OS process isolation, stripped env, temp cwd, and resource limits enforce containment).
_DISALLOWED_PY_MODULES = frozenset({
    "os", "subprocess", "shutil", "socket", "ctypes", "importlib",
    "multiprocessing", "pty", "fcntl", "signal", "webbrowser", "http", "urllib",
})
_DISALLOWED_PY_CALLS = frozenset({"__import__", "eval", "exec", "compile", "open"})


def _validate_python_ast(code: str) -> Optional[str]:
    """Perform static AST inspection on Python code as defense-in-depth."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None  # Let Python itself report syntax errors cleanly during execution

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in _DISALLOWED_PY_MODULES:
                    return f"Security Violation: Module '{root_mod}' is restricted in sandbox execution."
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root_mod = node.module.split(".")[0]
                if root_mod in _DISALLOWED_PY_MODULES:
                    return f"Security Violation: Module '{root_mod}' is restricted in sandbox execution."
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in _DISALLOWED_PY_CALLS:
                return f"Security Violation: Builtin '{node.func.id}' is restricted in sandbox execution."
    return None


def _build_sanitized_env() -> Dict[str, str]:
    """
    Create a minimal environment for child processes so secrets
    (GROQ_API_KEY, GITHUB_TOKEN, DATABASE_URL, etc.) are never exposed.
    """
    safe_env: Dict[str, str] = {
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    passthrough_keys = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
    for key in passthrough_keys:
        val = os.environ.get(key)
        if val:
            safe_env[key] = val
    return safe_env


def _truncate_output(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    return text[:MAX_OUTPUT_CHARS] + "\n...[Output truncated]"


def _posix_runtime_limits(timeout: int, apply_data_limit: bool = True):
    """Apply safe CPU, optional data heap, and file-size limits on POSIX runtime processes."""
    import resource

    cpu_limit = max(int(timeout) + 2, 10)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit))
    if apply_data_limit:
        resource.setrlimit(resource.RLIMIT_DATA, (MAX_MEMORY_BYTES, MAX_MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (8 * 1024 * 1024, 8 * 1024 * 1024))  # 8 MB max file write


def _run_subprocess_isolated(
    cmd: List[str],
    cwd: str,
    env: Dict[str, str],
    timeout: int,
    is_compile: bool = False,
    stdin_data: str = "",
    apply_data_limit: bool = True,
) -> subprocess.CompletedProcess:
    """
    Execute a subprocess inside an isolated working directory with stripped env,
    strict timeout, and OS-level memory/process limits where supported.
    """
    popen_kwargs: dict = {
        "cwd": cwd,
        "env": env,
        "stdin": subprocess.DEVNULL if is_compile else subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
    }
    if os.name == "posix":
        if not is_compile:
            popen_kwargs["preexec_fn"] = lambda: _posix_runtime_limits(timeout, apply_data_limit=apply_data_limit)
        popen_kwargs["start_new_session"] = True
    elif os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

    job_handle = None
    proc = subprocess.Popen(cmd, **popen_kwargs)

    if os.name == "nt":
        job_handle = _attach_windows_job_object(proc._handle)

    try:
        comm_input = None if is_compile else stdin_data
        stdout, stderr = proc.communicate(input=comm_input, timeout=timeout)
        return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            import signal
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                proc.kill()
        else:
            proc.kill()
        proc.communicate()
        raise
    finally:
        if job_handle is not None:
            _close_windows_handle(job_handle)


def _attach_windows_job_object(process_handle: int):
    """Best-effort Windows Job Object enforcing memory cap and process-tree kill on close."""
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
        JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
        JobObjectExtendedLimitInformation = 9

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None

        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = (
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        )
        info.BasicLimitInformation.ActiveProcessLimit = 16
        info.ProcessMemoryLimit = MAX_MEMORY_BYTES

        ok = kernel32.SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok or not kernel32.AssignProcessToJobObject(job, process_handle):
            kernel32.CloseHandle(job)
            return None
        return job
    except Exception:
        return None


def _close_windows_handle(handle: int) -> None:
    try:
        import ctypes
        ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        pass


def execute_isolated_code(
    code: str,
    language: str,
    timeout: int = RUN_TIMEOUT_SECONDS,
    stdin_data: str = "",
) -> ExecResponse:
    """
    Execute user or test code in an isolated temporary directory with stripped environment,
    resource limits, and strict timeouts. Reusable by both /api/execute and /api/validation.
    """
    if len(code) > MAX_CODE_CHARS:
        return ExecResponse(
            output="",
            error=f"Code size exceeds maximum allowed length ({MAX_CODE_CHARS} characters).",
            status="error",
        )
    if len(stdin_data) > MAX_STDIN_CHARS:
        return ExecResponse(
            output="",
            error=f"Standard input exceeds maximum allowed length ({MAX_STDIN_CHARS} characters).",
            status="error",
        )

    normalized_stdin = stdin_data if (not stdin_data or stdin_data.endswith("\n")) else f"{stdin_data}\n"

    lang = language.lower().strip()
    config = {
        "python": {"suffix": ".py", "cmd": [sys.executable, "-I"]},
        "javascript": {"suffix": ".js", "cmd": ["node"]},
        "cpp": {"suffix": ".cpp", "cmd": ["g++"], "compiled": True},
        "java": {"suffix": ".java", "cmd": ["javac"], "compiled": True, "filename": "Main.java"},
        "csharp": {"suffix": ".cs", "cmd": ["csc"], "compiled": True},
        "go": {"suffix": ".go", "cmd": ["go"]},
        "rust": {"suffix": ".rs", "cmd": ["rustc"], "compiled": True},
        "php": {"suffix": ".php", "cmd": ["php"]},
        "ruby": {"suffix": ".rb", "cmd": ["ruby"]},
    }

    if lang not in config:
        return ExecResponse(
            output="",
            error=f"Execution for '{lang}' is not supported in this environment.",
            status="error",
        )

    conf = config[lang]
    if shutil.which(conf["cmd"][0]) is None:
        return ExecResponse(
            output="",
            error=f"Environment Error: '{conf['cmd'][0]}' not found in PATH.",
            status="error",
        )

    if lang == "python":
        violation = _validate_python_ast(code)
        if violation:
            return ExecResponse(output="", error=violation, status="error")

    safe_env = _build_sanitized_env()

    try:
        with tempfile.TemporaryDirectory(prefix="codeworks_exec_") as temp_dir:
            safe_env["TEMP"] = temp_dir
            safe_env["TMP"] = temp_dir
            safe_env["TMPDIR"] = temp_dir
            safe_env["HOME"] = temp_dir

            filename = conf.get("filename", f"main{conf['suffix']}")
            source_path = os.path.join(temp_dir, filename)
            with open(source_path, "w", encoding="utf-8") as f:
                f.write(code)

            if lang == "python":
                result = _run_subprocess_isolated([sys.executable, "-I", source_path], temp_dir, safe_env, timeout, stdin_data=normalized_stdin)
            elif lang == "javascript":
                result = _run_subprocess_isolated(["node", "--max-old-space-size=128", source_path], temp_dir, safe_env, timeout, stdin_data=normalized_stdin, apply_data_limit=False)
            elif lang == "cpp":
                exe_path = os.path.join(temp_dir, "main.exe" if os.name == "nt" else "main")
                compile_res = _run_subprocess_isolated(["g++", source_path, "-o", exe_path], temp_dir, safe_env, COMPILE_TIMEOUT_SECONDS, is_compile=True)
                if compile_res.returncode != 0:
                    return ExecResponse(output="", error=_truncate_output(f"Compilation Error:\n{compile_res.stderr}"), status="error")
                result = _run_subprocess_isolated([exe_path], temp_dir, safe_env, timeout, stdin_data=normalized_stdin)
            elif lang == "java":
                compile_res = _run_subprocess_isolated(["javac", source_path], temp_dir, safe_env, COMPILE_TIMEOUT_SECONDS, is_compile=True)
                if compile_res.returncode != 0:
                    return ExecResponse(output="", error=_truncate_output(f"Compilation Error:\n{compile_res.stderr}"), status="error")
                result = _run_subprocess_isolated(["java", "-Xmx128m", "-Xms16m", "-cp", temp_dir, "Main"], temp_dir, safe_env, timeout, stdin_data=normalized_stdin, apply_data_limit=False)
            elif lang == "go":
                safe_env["GOCACHE"] = os.path.join(temp_dir, ".gocache")
                safe_env["GOPATH"] = os.path.join(temp_dir, ".gopath")
                result = _run_subprocess_isolated(["go", "run", source_path], temp_dir, safe_env, max(timeout, 15), is_compile=True, stdin_data=normalized_stdin, apply_data_limit=False)
            elif lang == "rust":
                exe_path = os.path.join(temp_dir, "main.exe" if os.name == "nt" else "main")
                compile_res = _run_subprocess_isolated(["rustc", source_path, "-o", exe_path], temp_dir, safe_env, COMPILE_TIMEOUT_SECONDS, is_compile=True)
                if compile_res.returncode != 0:
                    return ExecResponse(output="", error=_truncate_output(f"Compilation Error:\n{compile_res.stderr}"), status="error")
                result = _run_subprocess_isolated([exe_path], temp_dir, safe_env, timeout, stdin_data=normalized_stdin)
            elif lang == "csharp":
                exe_path = os.path.join(temp_dir, "Main.exe")
                compile_res = _run_subprocess_isolated(["csc", source_path, f"/out:{exe_path}"], temp_dir, safe_env, COMPILE_TIMEOUT_SECONDS, is_compile=True)
                if compile_res.returncode != 0:
                    return ExecResponse(output="", error=_truncate_output(f"Compilation Error:\n{compile_res.stderr}"), status="error")
                result = _run_subprocess_isolated([exe_path], temp_dir, safe_env, timeout, stdin_data=normalized_stdin)
            else:
                result = _run_subprocess_isolated(conf["cmd"] + [source_path], temp_dir, safe_env, timeout, stdin_data=normalized_stdin)

            output = _truncate_output(result.stdout or "")
            error = _truncate_output(result.stderr or "")
            status = "success" if result.returncode == 0 else "error"

            if status == "error" and "EOFError" in error and not stdin_data:
                error = f"{error.rstrip()}\nHint: Your code requested standard input (e.g. input()). Enter values in the 'Program Input (stdin)' box before clicking Run."

            if error and not output and status == "success":
                output = error
                error = ""

            return ExecResponse(output=output, error=error, status=status)

    except subprocess.TimeoutExpired:
        return ExecResponse(output="", error="Execution timed out (Limit exceeded)", status="error")
    except Exception as e:
        return ExecResponse(output="", error=str(e), status="error")


@execution_router.post("", response_model=ExecResponse)
async def execute_code(request: ExecRequest):
    return execute_isolated_code(request.code, request.language, stdin_data=request.stdin)
