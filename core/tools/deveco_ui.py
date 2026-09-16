"""DevEco CLI UI tool: layout / screenshot / tap / swipe, plus Home/Back via hdc."""

import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from core.tools.bash import format_bash_result
from core.tools.deveco import run_devecocli
from core.tools.fs import _read_image

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_SAVED_RE = re.compile(r"Screenshot saved to\s+(.+)", re.I)

UI_ACTIONS = (
    "screenshot",
    "layout",
    "click",
    "doubleclick",
    "longclick",
    "swipe",
    "fling",
    "drag",
    "dircfling",
    "text",
    "key_event",
)

_KEY_EVENTS = {"Home", "Back"}


def _device_flag() -> list[str]:
    device = os.environ.get("A2H_DEVICE", "").strip()
    return ["--device", device] if device else []


def _cli_file_path(path: Path) -> str:
    """Absolute path with forward slashes so Git Bash does not eat backslashes."""
    return str(Path(path).resolve()).replace("\\", "/")


def _saved_screenshot_path(stdout: str) -> Optional[Path]:
    text = _ANSI_RE.sub("", stdout or "")
    match = _SAVED_RE.search(text)
    if not match:
        return None
    raw = match.group(1).strip().strip('"')
    found = Path(raw)
    return found if found.is_file() else None


def _unique_png(work_dir: str, screenshot_name: str) -> Path:
    images = Path(work_dir).resolve() / "images"
    images.mkdir(parents=True, exist_ok=True)
    name = (screenshot_name or "").strip() or datetime.now().strftime("screenshot_%Y%m%d_%H%M%S_%f")
    if not name.lower().endswith(".png"):
        name += ".png"
    path = images / name
    if path.exists():
        stem = path.stem
        path = images / f"{stem}_{datetime.now().strftime('%H%M%S_%f')}.png"
    return path


def _take_screenshot(work_dir: str, screenshot_name: str, cwd: Path) -> dict:
    path = _unique_png(work_dir, screenshot_name)
    args = ["ui", "screenshot", "--path", _cli_file_path(path)] + _device_flag()
    result = run_devecocli(args, cwd=cwd, timeout=30, max_bytes=8192)
    if not path.exists():
        saved = _saved_screenshot_path(result.get("stdout") or "")
        if saved is not None:
            shutil.copy2(saved, path)
    if not path.exists():
        return {
            "type": "error",
            "content": "Screenshot failed: file was not created.\n" + format_bash_result(result),
        }
    img = _read_image(path)
    return img


def _hdc_key_event(key: str) -> dict:
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            ["hdc", "shell", "uitest", "uiInput", "keyEvent", key],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return {
            "exit_code": proc.returncode,
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "truncated": False,
        }
    except FileNotFoundError:
        return {
            "exit_code": -1,
            "stdout": "",
            "stderr": "hdc not found on PATH (needed for Home/Back key events)",
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "truncated": False,
        }
    except subprocess.TimeoutExpired:
        return {
            "exit_code": -1,
            "stdout": "",
            "stderr": "hdc keyEvent timed out",
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "truncated": False,
        }


def _require_xy(x, y, label: str) -> Optional[str]:
    if x is None or y is None:
        return f"Error: {label} requires numeric x and y coordinates."
    return None


def tool_deveco_ui(
    action: str = "screenshot",
    x: int = None,
    y: int = None,
    x2: int = None,
    y2: int = None,
    text: str = "",
    direction: str = "",
    key: str = "",
    screenshot_name: str = "",
    work_dir: str = ".",
    project_name: str = "",
):
    action = (action or "screenshot").strip().lower()
    if action not in UI_ACTIONS:
        return {
            "type": "error",
            "content": "Unsupported action. Use: " + ", ".join(UI_ACTIONS),
        }

    cwd = Path(work_dir).resolve()
    extra = _device_flag()

    if action == "layout":
        result = run_devecocli(["ui", "layout"] + extra, cwd=cwd, timeout=30, max_bytes=65536)
        # Default text format, do not persist. Return CLI output only (no screenshot).
        return format_bash_result(result)

    if action == "screenshot":
        return _take_screenshot(work_dir, screenshot_name or "screenshot", cwd)

    if action == "key_event":
        key_name = (key or "").strip()
        if key_name not in _KEY_EVENTS:
            return {
                "type": "error",
                "content": "key_event only supports key=Home or key=Back.",
            }
        result = _hdc_key_event(key_name)
        if result.get("exit_code") not in (0, None) and result.get("stderr"):
            return {"type": "error", "content": format_bash_result(result)}
        img = _take_screenshot(work_dir, screenshot_name or f"key_{key_name}", cwd)
        if isinstance(img, dict) and img.get("type") == "image":
            return [
                f"key_event {key_name} ok",
                img,
            ]
        return img

    args = ["ui", action]
    if action in ("click", "doubleclick", "longclick"):
        err = _require_xy(x, y, action)
        if err:
            return {"type": "error", "content": err}
        args += [str(int(x)), str(int(y))]
    elif action in ("swipe", "fling", "drag"):
        if None in (x, y, x2, y2):
            return {
                "type": "error",
                "content": f"{action} requires x y x2 y2 coordinates.",
            }
        args += [str(int(x)), str(int(y)), str(int(x2)), str(int(y2))]
    elif action == "dircfling":
        direction = (direction or "").strip().lower()
        if direction not in ("up", "down", "left", "right"):
            return {
                "type": "error",
                "content": "dircfling requires direction=up|down|left|right.",
            }
        args += [direction]
    elif action == "text":
        if not str(text or ""):
            return {"type": "error", "content": "text action requires the text parameter."}
        args += [str(text)]
        if x is not None and y is not None:
            args += [str(int(x)), str(int(y))]
    else:
        return {"type": "error", "content": f"Unhandled UI action: {action}"}

    args += extra
    result = run_devecocli(args, cwd=cwd, timeout=30, max_bytes=8192)
    if result.get("exit_code") not in (0, None) and result.get("stderr"):
        return {"type": "error", "content": "UI action failed.\n" + format_bash_result(result)}

    img = _take_screenshot(work_dir, screenshot_name or action, cwd)
    if isinstance(img, dict) and img.get("type") == "image":
        caption = f"{action} ok"
        if x is not None and y is not None:
            caption += f" at ({int(x)}, {int(y)})"
        return [caption, img]
    return img


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "deveco_ui",
            "description": (
                "Purpose: Inspect and interact with the HarmonyOS emulator UI via DevEco CLI, "
                "then capture a screenshot (except layout). "
                "When to use: dump the visible layout as default text, tap/swipe/type, or "
                "screenshot the current screen. "
                "Caveats: screenshot_name is required on every call (PNG stem, no path or "
                "extension); files are written to images/. The tool never overwrites PNGs. "
                "layout rectangles are [x1,y1,x2,y2]: (x1,y1) top-left, (x2,y2) bottom-right. "
                "layout is not saved to disk and only includes on-screen nodes; scroll first. "
                "Clicks use coordinates from layout or PageMap. "
                "key_event supports only Home/Back (via hdc). "
                "Do not retry a failed action; mark the test FAIL."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": list(UI_ACTIONS),
                        "description": (
                            "screenshot | layout | click | doubleclick | longclick | "
                            "swipe | fling | drag | dircfling | text | key_event"
                        ),
                    },
                    "x": {"type": "integer", "description": "X coordinate (click/text/swipe start)."},
                    "y": {"type": "integer", "description": "Y coordinate."},
                    "x2": {"type": "integer", "description": "End X for swipe/fling/drag."},
                    "y2": {"type": "integer", "description": "End Y for swipe/fling/drag."},
                    "text": {"type": "string", "description": "Text to type for action=text."},
                    "direction": {
                        "type": "string",
                        "enum": ["up", "down", "left", "right"],
                        "description": "For dircfling.",
                    },
                    "key": {
                        "type": "string",
                        "enum": ["Home", "Back"],
                        "description": "For key_event.",
                    },
                    "screenshot_name": {
                        "type": "string",
                        "description": "Required. PNG stem without path or extension, saved under images/.",
                    },
                },
                "required": ["screenshot_name"],
            },
        },
    }
]
