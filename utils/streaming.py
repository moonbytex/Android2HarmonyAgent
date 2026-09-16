from typing import Generator, Optional

from config.model_config import normalize_reasoning_effort


def _reasoning_from_delta(delta) -> Optional[str]:
    if delta is None:
        return None
    text = getattr(delta, "reasoning_content", None)
    if text:
        return text
    reasoning = getattr(delta, "reasoning", None)
    if reasoning is None:
        return None
    if isinstance(reasoning, str):
        return reasoning
    content = getattr(reasoning, "content", None)
    if content:
        return content
    details = getattr(delta, "reasoning_details", None)
    if isinstance(details, str):
        return details
    return None


def _usage_dict(usage) -> dict:
    if usage is None:
        return {}
    reasoning_tokens = 0
    details = getattr(usage, "completion_tokens_details", None)
    if details is not None:
        reasoning_tokens = getattr(details, "reasoning_tokens", 0) or 0
    if not reasoning_tokens:
        reasoning_tokens = getattr(usage, "reasoning_tokens", 0) or 0
    return {
        "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
        "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
        "total_tokens": getattr(usage, "total_tokens", 0) or 0,
        "reasoning_tokens": reasoning_tokens or 0,
    }


def stream_response(
    client,
    model: str,
    messages: list[dict],
    tools: Optional[list[dict]] = None,
    max_tokens: int = 8192,
    enable_thinking: bool = True,
    reasoning_effort: str = "xhigh",
) -> Generator[tuple[str, dict], None, None]:
    """Stream a Chat Completions response from an OpenAI-compatible API.

    Yields (chunk_type, data):
      - ("reasoning", {"text": "..."})
      - ("content", {"text": "..."})
      - ("tool_calls", {"tool_calls": [...]})
      - ("reasoning_full", {"text": "..."})
      - ("usage", {...})
    """
    kwargs = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if tools:
        kwargs["tools"] = tools

    reasoning_effort = normalize_reasoning_effort(reasoning_effort)
    extra_body = {"enable_thinking": enable_thinking, "reasoning_effort": reasoning_effort}
    kwargs["extra_body"] = extra_body

    try:
        response = client.chat.completions.create(reasoning_effort=reasoning_effort, **kwargs)
    except TypeError:
        response = client.chat.completions.create(**kwargs)

    tool_call_accumulators: dict[int, dict] = {}
    reasoning_text = ""
    is_answering = False
    usage_data = {}

    for chunk in response:
        if getattr(chunk, "usage", None):
            usage_data = _usage_dict(chunk.usage)

        choices = chunk.choices or []
        if not choices:
            continue

        delta = choices[0].delta
        if delta is None:
            continue

        piece = _reasoning_from_delta(delta)
        if piece:
            reasoning_text += piece
            if not is_answering:
                yield ("reasoning", {"text": piece})

        if delta.content is not None:
            if not is_answering:
                is_answering = True
            yield ("content", {"text": delta.content})

        if delta.tool_calls:
            for tc in delta.tool_calls:
                index = tc.index
                if index not in tool_call_accumulators:
                    tool_call_accumulators[index] = {
                        "id": tc.id or "",
                        "type": tc.type or "function",
                        "function": {"name": "", "arguments": ""},
                        "index": index,
                    }
                acc = tool_call_accumulators[index]
                if tc.id:
                    acc["id"] = tc.id
                if tc.type:
                    acc["type"] = tc.type
                if tc.function:
                    if tc.function.name:
                        acc["function"]["name"] = tc.function.name
                    if tc.function.arguments:
                        acc["function"]["arguments"] += tc.function.arguments
                if tc.index:
                    acc["index"] = tc.index

    if reasoning_text:
        yield ("reasoning_full", {"text": reasoning_text})
    if tool_call_accumulators:
        yield ("tool_calls", {"tool_calls": list(tool_call_accumulators.values())})
    if usage_data:
        yield ("usage", usage_data)
