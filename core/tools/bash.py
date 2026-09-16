"""Git Bash command runner and `bash` tool."""

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

GIT_BASH_CANDIDATES = (
    Path(r"C:\Program Files\Git\bin\bash.exe"),
    Path(r"C:\Program Files (x86)\Git\bin\bash.exe"),
)

DEFAULT_MAX_BYTES = 32768


def find_git_bash() -> Path:
    env = os.environ.get("GIT_BASH", "").strip()
    if env:
        p = Path(env)
        if p.is_file():
            return p
    for candidate in GIT_BASH_CANDIDATES:
        if candidate.is_file():
            return candidate
    for name in ("bash.exe", "bash"):
        found = shutil.which(name)
        if found:
            return Path(found)
    raise FileNotFoundError(
        "Git Bash not found. Install Git for Windows or set GIT_BASH to bash.exe"
    )


def to_posix(path: Path) -> str:
    resolved = Path(path).resolve()
    s = str(resolved)
    if len(s) >= 2 and s[1] == ":":
        return f"/{s[0].lower()}{s[2:].replace(chr(92), '/')}"
    return s.replace("\\", "/")


def _looks_binary(data: bytes) -> bool:
    return b"\x00" in data[:1024]


def _decode_and_trim(data: bytes, max_bytes: int) -> tuple[str, bool]:
    truncated = len(data) > max_bytes
    chunk = data[:max_bytes]
    if _looks_binary(chunk):
        return "[binary output omitted]", truncated
    text = chunk.decode("utf-8", errors="replace")
    if truncated:
        text += f"\n\n... (truncated at {max_bytes} bytes)"
    return text, truncated


def _kill_process_tree(proc: subprocess.Popen):
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=10,
            )
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def run_git_bash(
    command: str,
    cwd: Path,
    timeout: int = 120,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict:
    """Run `command` in Git Bash. cwd must already be resolved and allowed."""
    bash = find_git_bash()
    cwd = Path(cwd).resolve()
    t0 = time.perf_counter()
    creationflags = 0
    if sys.platform == "win32" and hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        proc = subprocess.Popen(
            [str(bash), "-lc", command],
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )
        try:
            stdout_b, stderr_b = proc.communicate(timeout=timeout)
            exit_code = proc.returncode if proc.returncode is not None else -1
        except subprocess.TimeoutExpired:
            _kill_process_tree(proc)
            try:
                stdout_b, stderr_b = proc.communicate(timeout=5)
            except Exception:
                stdout_b, stderr_b = b"", b""
            duration_ms = int((time.perf_counter() - t0) * 1000)
            return {
                "exit_code": -1,
                "stdout": "",
                "stderr": f"Error: Command timed out after {timeout}s",
                "duration_ms": duration_ms,
                "truncated": False,
                "timed_out": True,
            }
    except FileNotFoundError as e:
        return {
            "exit_code": -1,
            "stdout": "",
            "stderr": f"Error: failed to start Git Bash: {e}",
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "truncated": False,
            "timed_out": False,
        }

    stdout, t1 = _decode_and_trim(stdout_b or b"", max_bytes)
    stderr, t2 = _decode_and_trim(stderr_b or b"", max_bytes)
    return {
        "exit_code": exit_code,
        "stdout": stdout,
        "stderr": stderr,
        "duration_ms": int((time.perf_counter() - t0) * 1000),
        "truncated": t1 or t2,
        "timed_out": False,
    }


def format_bash_result(result: dict) -> str:
    parts = [
        f"exit_code: {result.get('exit_code')}",
        f"duration_ms: {result.get('duration_ms')}",
        f"truncated: {str(bool(result.get('truncated'))).lower()}",
    ]
    stdout = (result.get("stdout") or "").rstrip()
    stderr = (result.get("stderr") or "").rstrip()
    if stdout:
        parts.extend(["", "--- stdout ---", stdout])
    if stderr:
        parts.extend(["", "--- stderr ---", stderr])
    if not stdout and not stderr:
        parts.append("(no output)")
    return "\n".join(parts)


def _ensure_cwd_inside(work_dir: Path, cwd: Path) -> Path:
    work = work_dir.resolve()
    target = cwd.resolve()
    try:
        target.relative_to(work)
    except ValueError:
        raise ValueError(f"cwd must stay inside work_dir ({work}); got {target}")
    return target


def command_touches_runs(command: str) -> bool:
    normalized = (command or "").replace("\\", "/")
    return bool(re.search(r'(^|[^A-Za-z0-9])_runs(/|[^A-Za-z0-9]|$)', normalized))


def tool_bash(command: str = "", timeout: int = 120, work_dir: str = ".") -> str:
    if not str(command or "").strip():
        return "Error: empty command. Provide a Git Bash command string."
    if command_touches_runs(command):
        return "Error: refusing to access `_runs/` from bash. That directory is experiment logs, not project source."
    timeout = max(1, min(int(timeout or 120), 600))
    work = Path(work_dir).resolve()
    try:
        cwd = _ensure_cwd_inside(work, work)
    except ValueError as e:
        return f"Error: {e}"
    result = run_git_bash(command, cwd=cwd, timeout=timeout)
    return format_bash_result(result)


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": (
                "Purpose: Run a shell command in Git Bash and return stdout/stderr. "
                "When to use: copy resources (`cp -r`), run `scripts/generate_image_intros.py`, "
                "or other local shell tasks that have no dedicated tool. "
                "Caveats: Windows uses Git Bash (not PowerShell); chain commands with `&&`. "
                "cwd is the agent work directory and cannot escape it. Do not read `_runs/`. "
                "Output is capped at 32KB. Non-zero exit codes are returned, not raised. Do not "
                "use this for HarmonyOS build/install/UI — use `deveco` / `deveco_ui` instead."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Git Bash command. Prefer `&&` between steps.",
                    },
                    "timeout": {
                        "type": "integer",
                        "description": "Timeout in seconds (default 120, max 600).",
                    },
                },
                "required": ["command"],
            },
        },
    }
]
