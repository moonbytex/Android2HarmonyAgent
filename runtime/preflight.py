"""Environment checks before a convert/analyze/generate run."""

from pathlib import Path
from typing import Optional


def find_android_dir(work_dir: str) -> Optional[Path]:
    p = Path(work_dir)
    if not p.exists():
        return None
    candidates = sorted(
        d for d in p.iterdir() if d.is_dir() and d.name.lower().endswith("_android")
    )
    return candidates[0] if candidates else None


def preflight(
    work_dir: str,
    api_key: str = "",
    require_api_key: bool = True,
    require_deveco: bool = False,
    require_emulator: bool = False,
) -> list[str]:
    errors = []
    wd = Path(work_dir)
    if not wd.exists():
        errors.append(f"work_dir does not exist: {work_dir}")
        return errors

    try:
        from core.tools.bash import find_git_bash

        find_git_bash()
    except Exception as e:
        errors.append(f"Git Bash not found: {e}")

    if require_api_key and not api_key:
        errors.append("API key missing: set A2H_API_KEY / OPENAI_API_KEY or pass --api-key")

    if find_android_dir(work_dir) is None:
        errors.append("no *_Android directory under work_dir")

    if require_deveco:
        try:
            from core.tools.bash import run_git_bash

            result = run_git_bash("command -v devecocli", cwd=wd, timeout=20, max_bytes=4096)
            if result["exit_code"] != 0 or not (result.get("stdout") or "").strip():
                errors.append("devecocli not found in Git Bash PATH")
        except Exception as e:
            errors.append(f"devecocli check failed: {e}")

    if require_emulator:
        try:
            from core.tools.bash import run_git_bash

            result = run_git_bash(
                "devecocli device list", cwd=wd, timeout=30, max_bytes=8192
            )
            out = (result.get("stdout") or "") + (result.get("stderr") or "")
            if result["exit_code"] != 0:
                errors.append("devecocli device list failed; is an emulator running?")
            elif "No active" in out or "no device" in out.lower():
                errors.append("no active HarmonyOS device/emulator")
        except Exception as e:
            errors.append(f"emulator check failed: {e}")

    return errors
