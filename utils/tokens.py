"""Approximate token counts for conversation messages (CJK ~1, latin ~4 chars)."""

import json
import re

IMAGE_TOKENS = 768
MSG_OVERHEAD = 4
_CJK_RE = re.compile(r"[\u3400-\u9fff\uF900-\uFAFF\u3040-\u30ff\uac00-\ud7af]")


def count_text(text: str) -> int:
    if not text:
        return 0
    n_cjk = len(_CJK_RE.findall(text))
    n_other = max(0, len(text) - n_cjk)
    return n_cjk + (n_other + 3) // 4


def count_content(content) -> int:
    if content is None:
        return 0
    if isinstance(content, str):
        return count_text(content)
    if isinstance(content, list):
        total = 0
        for part in content:
            if isinstance(part, dict):
                if part.get("type") in ("image_url", "image"):
                    total += IMAGE_TOKENS
                else:
                    total += count_text(str(part.get("text") or ""))
            else:
                total += count_text(str(part))
        return total
    if isinstance(content, dict):
        if content.get("type") in ("image_url", "image"):
            return IMAGE_TOKENS
        return count_text(json.dumps(content, ensure_ascii=False))
    return count_text(str(content))


def count_tool_calls(tool_calls) -> int:
    if not tool_calls:
        return 0
    return count_text(json.dumps(tool_calls, ensure_ascii=False))


def count_messages_tokens(messages: list) -> int:
    """Tokens in the message list that forms model context (counted once, not per round)."""
    total = 0
    for msg in messages or []:
        total += MSG_OVERHEAD
        total += count_content(msg.get("content"))
        total += count_tool_calls(msg.get("tool_calls"))
    return total
