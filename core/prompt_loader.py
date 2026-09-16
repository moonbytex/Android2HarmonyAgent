"""Load system prompts from prompts_*.md and substitute placeholders."""

from pathlib import Path

_PROMPT_FILES = {
    "code_comprehension": "prompts_code_comprehension.md",
    "code_generation": "prompts_code_generation.md",
    "code_test": "prompts_code_test.md",
    "code_test_executor": "prompts_code_test_executor.md",
    "image_intro": "prompts_image_intro.md",
}

_CACHE: dict[str, str] = {}


def _prompts_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def load_prompt(
    agent_name: str,
    project_name: str = "",
    work_dir: str = ".",
    version: str = "",
) -> str:
    filename = _PROMPT_FILES.get(agent_name)
    if filename is None:
        return ""
    path = _prompts_dir() / filename
    if not path.exists():
        return ""

    cache_key = f"{agent_name}:{work_dir}:{project_name}:{version}"
    cached = _CACHE.get(cache_key)
    if cached is not None:
        return cached

    text = path.read_text(encoding="utf-8")
    text = text.replace("{project_name}", project_name or "")
    text = text.replace("{work_dir}", work_dir or "")
    if version:
        text = text.replace("{version}", version)

    _CACHE[cache_key] = text
    return text


def reload_prompt(agent_name: str) -> str:
    filename = _PROMPT_FILES.get(agent_name)
    if filename is None:
        return ""
    path = _prompts_dir() / filename
    if not path.exists():
        return ""
    keys_to_remove = [k for k in _CACHE if k.startswith(f"{agent_name}:")]
    for k in keys_to_remove:
        _CACHE.pop(k, None)
    return path.read_text(encoding="utf-8")
