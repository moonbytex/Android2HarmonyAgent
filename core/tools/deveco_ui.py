"""UI tool: layout via DevEco CLI; gestures and screenshots via hdc."""

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from core.tools.bash import format_bash_result
from core.tools.deveco import run_devecocli
from core.tools.fs import _read_image

_CLICK_COMMAND = {
    "click": "click",
    "doubleclick": "doubleClick",
    "longclick": "longClick",
}
_DIRCFLING_CODE = {"left": "0", "right": "1", "up": "2", "down": "3"}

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

_GESTURE_ACTIONS = (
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


def _hdc_command(args: list[str]) -> list[str]:
    device = os.environ.get("A2H_DEVICE", "").strip()
    cmd = ["hdc"]
    if device:
        cmd += ["-t", device]
    return cmd + args


def _hdc(args: list[str], timeout: int = 30, cwd: Path = None) -> dict:
    cmd = _hdc_command(args)
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(cwd) if cwd else None,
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
            "stderr": "hdc not found on PATH",
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "truncated": False,
        }
    except subprocess.TimeoutExpired:
        return {
            "exit_code": -1,
            "stdout": "",
            "stderr": "hdc command timed out",
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "truncated": False,
        }


def _hdc_ok(result: dict) -> bool:
    return result.get("exit_code") in (0, None)


_SCREENSHOT_ATTEMPTS = 3
_SCREENSHOT_RETRY_S = 0.4
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"


def _valid_image_file(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 24:
            return False
        with path.open("rb") as f:
            header = f.read(8)
    except OSError:
        return False
    return header.startswith(_PNG_MAGIC) or header.startswith(_JPEG_MAGIC)


def _discard_bad_image(path: Path) -> None:
    try:
        if path.exists() and not _valid_image_file(path):
            path.unlink()
    except OSError:
        pass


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
    file_name = path.name
    remote = f"/data/local/tmp/{file_name}"
    last_detail = "Screenshot failed."
    for attempt in range(_SCREENSHOT_ATTEMPTS):
        if attempt:
            time.sleep(_SCREENSHOT_RETRY_S)
            _discard_bad_image(path)
        captured = _hdc(["shell", "uitest", "screenCap", "-p", remote])
        if not _hdc_ok(captured):
            last_detail = "Screenshot failed.\n" + format_bash_result(captured)
            continue
        received = _hdc(["file", "recv", remote, "images/"], cwd=cwd)
        if not _hdc_ok(received) or not path.exists():
            last_detail = "Screenshot failed: file was not created.\n" + format_bash_result(received)
            continue
        if _valid_image_file(path):
            return _read_image(path)
        size = path.stat().st_size if path.exists() else 0
        last_detail = f"Screenshot failed: file was empty or not an image ({size} bytes)."
        _discard_bad_image(path)
    return {"type": "error", "content": last_detail}


def _hdc_key_event(key: str) -> dict:
    return _hdc(["shell", "uitest", "uiInput", "keyEvent", key])


def _require_xy(x, y, label: str) -> Optional[str]:
    if x is None or y is None:
        return f"Error: {label} requires numeric x and y coordinates."
    return None


def _caption(action: str, x, y) -> str:
    caption = f"{action} ok"
    if x is not None and y is not None:
        try:
            caption += f" at ({int(x)}, {int(y)})"
        except (TypeError, ValueError):
            pass
    return caption


def _attach_screenshot(caption: str, work_dir: str, screenshot_name: str, cwd: Path):
    name = (screenshot_name or "").strip()
    if not name:
        return caption
    img = _take_screenshot(work_dir, name, cwd)
    if isinstance(img, dict) and img.get("type") == "image":
        return [caption, img]
    return img


def _run_gesture(
    action: str,
    x=None,
    y=None,
    x2=None,
    y2=None,
    text: str = "",
    direction: str = "",
    key: str = "",
):
    """Run one gesture. Returns {"ok": True, "caption": str} or {"ok": False, "error": dict}."""
    if action == "key_event":
        key_name = (key or "").strip()
        if key_name not in _KEY_EVENTS:
            return {
                "ok": False,
                "error": {
                    "type": "error",
                    "content": "key_event only supports key=Home or key=Back.",
                },
            }
        result = _hdc_key_event(key_name)
        if not _hdc_ok(result):
            return {"ok": False, "error": {"type": "error", "content": format_bash_result(result)}}
        return {"ok": True, "caption": f"key_event {key_name} ok"}

    if action in _CLICK_COMMAND:
        err = _require_xy(x, y, action)
        if err:
            return {"ok": False, "error": {"type": "error", "content": err}}
        hdc_args = [
            "shell", "uitest", "uiInput", _CLICK_COMMAND[action], str(int(x)), str(int(y)),
        ]
    elif action in ("swipe", "fling", "drag"):
        if None in (x, y, x2, y2):
            return {
                "ok": False,
                "error": {
                    "type": "error",
                    "content": f"{action} requires x y x2 y2 coordinates.",
                },
            }
        hdc_args = [
            "shell", "uitest", "uiInput", action,
            str(int(x)), str(int(y)), str(int(x2)), str(int(y2)),
        ]
    elif action == "dircfling":
        direction = (direction or "").strip().lower()
        code = _DIRCFLING_CODE.get(direction)
        if code is None:
            return {
                "ok": False,
                "error": {
                    "type": "error",
                    "content": "dircfling requires direction=up|down|left|right.",
                },
            }
        hdc_args = ["shell", "uitest", "uiInput", "dircFling", code]
    elif action == "text":
        if not str(text or ""):
            return {
                "ok": False,
                "error": {"type": "error", "content": "text action requires the text parameter."},
            }
        if x is not None and y is not None:
            hdc_args = [
                "shell", "uitest", "uiInput", "inputText",
                str(int(x)), str(int(y)), str(text),
            ]
        else:
            hdc_args = ["shell", "uitest", "uiInput", "text", str(text)]
    else:
        return {
            "ok": False,
            "error": {"type": "error", "content": f"Unhandled UI action: {action}"},
        }

    result = _hdc(hdc_args)
    if not _hdc_ok(result):
        return {
            "ok": False,
            "error": {"type": "error", "content": "UI action failed.\n" + format_bash_result(result)},
        }
    return {"ok": True, "caption": _caption(action, x, y)}


def _parse_steps(steps):
    if steps is None or steps == "" or steps == []:
        return [], None
    if isinstance(steps, str):
        try:
            steps = json.loads(steps)
        except json.JSONDecodeError as exc:
            return None, f"Error: steps must be a JSON array ({exc})."
    if not isinstance(steps, list):
        return None, "Error: steps must be a JSON array of action objects."
    return steps, None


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
    steps=None,
    work_dir: str = ".",
    project_name: str = "",
):
    cwd = Path(work_dir).resolve()
    parsed, err = _parse_steps(steps)
    if err:
        return {"type": "error", "content": err}

    if parsed:
        captions = []
        for i, step in enumerate(parsed):
            if not isinstance(step, dict):
                return {
                    "type": "error",
                    "content": f"Error: steps[{i}] must be an object with an action.",
                }
            step_action = (step.get("action") or "").strip().lower()
            if step_action not in _GESTURE_ACTIONS:
                return {
                    "type": "error",
                    "content": (
                        f"Error: steps[{i}] unsupported action. "
                        "Use click/doubleclick/longclick/swipe/fling/drag/dircfling/text/key_event."
                    ),
                }
            out = _run_gesture(
                step_action,
                x=step.get("x"),
                y=step.get("y"),
                x2=step.get("x2"),
                y2=step.get("y2"),
                text=step.get("text") or "",
                direction=step.get("direction") or "",
                key=step.get("key") or "",
            )
            if not out.get("ok"):
                return out["error"]
            captions.append(out["caption"])
        return _attach_screenshot("\n".join(captions), work_dir, screenshot_name, cwd)

    action = (action or "screenshot").strip().lower()
    if action not in UI_ACTIONS:
        return {
            "type": "error",
            "content": "Unsupported action. Use: " + ", ".join(UI_ACTIONS),
        }

    if action == "layout":
        result = run_devecocli(["ui", "layout"] + _device_flag(), cwd=cwd, timeout=30, max_bytes=65536)
        # Default text format, do not persist. Return CLI output only (no screenshot).
        return format_bash_result(result)

    if action == "screenshot":
        return _take_screenshot(work_dir, screenshot_name or "screenshot", cwd)

    out = _run_gesture(
        action,
        x=x,
        y=y,
        x2=x2,
        y2=y2,
        text=text,
        direction=direction,
        key=key,
    )
    if not out.get("ok"):
        return out["error"]
    return _attach_screenshot(out["caption"], work_dir, screenshot_name, cwd)


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "deveco_ui",
            "description": (
                "Purpose: One deveco_ui call clicks, swipes, types, or presses Home or Back, and "
                "if screenshot_name is set it takes one picture after that action in the same call. "
                "Do not finish the click, swipe, type, or key and then call action=screenshot. "
                "When to use: when one click, swipe, type, or key needs a picture after it, set "
                "screenshot_name on that call. When several of those actions run in a row and you "
                "only need the picture after the last one, pass steps and one screenshot_name. "
                "When you do not need to see the screen after the action, omit screenshot_name. "
                "When you are not clicking, swiping, typing, or pressing a key and only need a "
                "picture of the current screen, use action=screenshot. "
                "Caveats: layout returns text only and never screenshots. Rectangles are [x1,y1,x2,y2] "
                "(top-left, bottom-right), on-screen nodes only; scroll first. "
                "If there is no center point, layout first, then click ((x1+x2)/2, (y1+y2)/2). "
                "key_event is Home or Back only. "
                "A fully black or empty screenshot is an emulator flake, not a functional FAIL; "
                "retry screenshot then Home before marking FLAKE."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": list(UI_ACTIONS),
                        "description": (
                            "screenshot | layout | click | doubleclick | longclick | "
                            "swipe | fling | drag | dircfling | text | key_event. "
                            "Ignored when steps is set."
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
                        "description": (
                            "PNG stem, no path or extension, saved under images/. "
                            "Set it on the same call as the click, swipe, type, or key when you need "
                            "the picture after that action, and do not follow with action=screenshot. "
                            "Omit it when you do not need to see the screen. "
                            "action=screenshot uses it as the file stem; an omitted name is auto-generated."
                        ),
                    },
                    "steps": {
                        "type": "array",
                        "description": (
                            "JSON array of clicks, swipes, typing, or keys "
                            "[{action, x, y, x2, y2, text, direction, key}, ...]. "
                            "They run in order, and no picture is taken between them. "
                            "If screenshot_name is set, one picture is taken after the last action."
                        ),
                        "items": {
                            "type": "object",
                            "properties": {
                                "action": {"type": "string"},
                                "x": {"type": "integer"},
                                "y": {"type": "integer"},
                                "x2": {"type": "integer"},
                                "y2": {"type": "integer"},
                                "text": {"type": "string"},
                                "direction": {"type": "string"},
                                "key": {"type": "string"},
                            },
                        },
                    },
                },
                "required": [],
            },
        },
    }
]
