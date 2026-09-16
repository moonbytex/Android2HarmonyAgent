import os
from dataclasses import dataclass, field
from pathlib import Path

ALLOWED_REASONING_EFFORT = ("none", "minimal", "low", "medium", "high", "xhigh")
REASONING_EFFORT_ALIASES = {"max": "xhigh"}


def normalize_reasoning_effort(value: str) -> str:
    """Map aliases (e.g. max) onto values accepted by the Chat Completions API."""
    effort = (value or "xhigh").strip().lower()
    effort = REASONING_EFFORT_ALIASES.get(effort, effort)
    if effort not in ALLOWED_REASONING_EFFORT:
        return "xhigh"
    return effort


def _dotenv_get(name: str) -> str:
    """Read a key from the project .env without overriding existing env vars."""
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() == name:
            return value.strip().strip('"').strip("'")
    return ""


@dataclass
class ModelConfig:
    base_url: str = "https://api.mmapi.wiki/v1"
    api_key: str = ""
    model: str = "qwen3.6-plus"
    max_tokens: int = 32768
    extra_headers: dict = field(default_factory=dict)
    enable_thinking: bool = True
    # Highest supported effort on the current gateway is xhigh (`max` is aliased).
    reasoning_effort: str = "xhigh"
    # Idle read timeout for streamed Chat Completions (seconds). xhigh thinking
    # can be silent for a long time; OpenAI's default 600s is too short.
    request_timeout: float = 3600.0
    max_retries: int = 2

    def __post_init__(self):
        self.reasoning_effort = normalize_reasoning_effort(self.reasoning_effort)

    def resolved_api_key(self) -> str:
        return (
            self.api_key
            or os.environ.get("A2H_API_KEY", "")
            or _dotenv_get("A2H_API_KEY")
            or os.environ.get("OPENAI_API_KEY", "")
            or _dotenv_get("OPENAI_API_KEY")
        )


def create_client(config: ModelConfig):
    import httpx
    from openai import OpenAI

    api_key = config.resolved_api_key()
    read_timeout = None if config.request_timeout <= 0 else float(config.request_timeout)
    timeout = httpx.Timeout(connect=30.0, read=read_timeout, write=120.0, pool=30.0)
    return OpenAI(
        base_url=config.base_url,
        api_key=api_key,
        default_headers=config.extra_headers,
        timeout=timeout,
        max_retries=0,
    )
