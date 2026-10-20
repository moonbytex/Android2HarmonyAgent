from dataclasses import dataclass, field
from typing import Optional


def _tool_calls_for_api(tool_calls) -> list[dict]:
    cleaned = []
    for tc in tool_calls or []:
        fn = tc.get("function") or {}
        cleaned.append({
            "id": tc.get("id") or "",
            "type": tc.get("type") or "function",
            "function": {
                "name": fn.get("name") or "",
                "arguments": fn.get("arguments") if fn.get("arguments") is not None else "{}",
            },
        })
    return cleaned


def _usable_image_url(url: str) -> bool:
    if not isinstance(url, str):
        return False
    text = url.strip()
    if not text or "[omitted" in text:
        return False
    if text.startswith("data:"):
        payload = text.split(",", 1)[1] if "," in text else ""
        return bool(payload.strip())
    return text.startswith(("http://", "https://"))


def _path_from_image_caption(text: str) -> str:
    if not isinstance(text, str):
        return ""
    stripped = text.strip()
    if stripped.lower().startswith("image:"):
        return stripped.split(":", 1)[1].strip()
    return ""


def _reload_image_url(path: str, work_dir: str) -> Optional[dict]:
    if not path:
        return None
    from core.tools.fs import _is_image_file, _read_image, resolve_path

    target = resolve_path(path, work_dir or ".")
    if not _is_image_file(target):
        return None
    try:
        if target.stat().st_size < 24:
            return None
    except OSError:
        return None
    img = _read_image(target)
    if not (img.get("data") or "").strip():
        return None
    return {
        "type": "image_url",
        "image_url": {
            "url": f"data:{img.get('mime', 'image/png')};base64,{img.get('data', '')}",
        },
    }


def hydrate_message_content(content, work_dir: str = "."):
    """Restore omitted screenshot payloads; drop invalid image URLs."""
    if not isinstance(content, list):
        return content
    pending_path = ""
    out = []
    for part in content:
        if not isinstance(part, dict):
            out.append(part)
            continue
        if part.get("type") == "text":
            pending_path = _path_from_image_caption(part.get("text") or "") or pending_path
            out.append(part)
            continue
        if part.get("type") != "image_url":
            out.append(part)
            continue
        info = part.get("image_url") or {}
        url = info.get("url") or ""
        path = info.get("path") or pending_path
        pending_path = ""
        if _usable_image_url(url):
            out.append({"type": "image_url", "image_url": {"url": url}})
            continue
        restored = _reload_image_url(path, work_dir)
        if restored:
            out.append(restored)
    return out


def _message_for_api(msg: dict, work_dir: str = ".") -> dict:
    """Drop local-only fields (reasoning_content, stream index) before hitting the API."""
    entry = {"role": msg.get("role", "user")}
    if "content" in msg:
        entry["content"] = hydrate_message_content(msg["content"], work_dir)
    if msg.get("tool_call_id"):
        entry["tool_call_id"] = msg["tool_call_id"]
    if msg.get("name"):
        entry["name"] = msg["name"]
    if msg.get("tool_calls"):
        entry["tool_calls"] = _tool_calls_for_api(msg["tool_calls"])
    return entry


@dataclass
class Conversation:
    """Manages message history for a single agent."""

    system_prompt: str = ""
    messages: list[dict] = field(default_factory=list)
    work_dir: str = "."

    def add_message(self, role: str, content: str, tool_call_id: Optional[str] = None, name: Optional[str] = None, reasoning_content: Optional[str] = None):
        msg = {"role": role, "content": content}
        if tool_call_id:
            msg["tool_call_id"] = tool_call_id
        if name:
            msg["name"] = name
        if reasoning_content:
            msg["reasoning_content"] = reasoning_content
        self.messages.append(msg)

    def add_tool_result(self, tool_call_id: str, content):
        """Add a tool result message. Content can be str or list (for multimodal)."""
        msg = {"role": "tool", "content": content, "tool_call_id": tool_call_id}
        self.messages.append(msg)

    def to_api_messages(self) -> list[dict]:
        api_messages = []
        if self.system_prompt:
            api_messages.append({"role": "system", "content": self.system_prompt})
        for msg in self.messages:
            api_messages.append(_message_for_api(msg, self.work_dir))
        return api_messages

    def reset(self):
        self.messages.clear()

    def __len__(self):
        return len(self.messages)


class ConversationManager:
    """Manages independent conversation sessions for multiple agents."""

    def __init__(self):
        self._conversations: dict[str, Conversation] = {}

    def create_conversation(self, agent_name: str, system_prompt: str = "") -> Conversation:
        conv = Conversation(system_prompt=system_prompt)
        self._conversations[agent_name] = conv
        return conv

    def get_conversation(self, agent_name: str) -> Optional[Conversation]:
        return self._conversations.get(agent_name)

    def reset_conversation(self, agent_name: str):
        if agent_name in self._conversations:
            self._conversations[agent_name].reset()

    def list_agents(self) -> list[str]:
        return list(self._conversations.keys())
