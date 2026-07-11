import json
from typing import Generator, Optional


def stream_response(
    client,
    model: str,
    messages: list[dict],
    tools: Optional[list[dict]] = None,
    temperature: float = 0.7,
    max_tokens: int = 8192,
    enable_thinking: bool = True,
) -> Generator[tuple[str, dict], None, None]:
    """Stream response from OpenAI-compatible API.

    Yields tuples of (chunk_type, data):
      - ("reasoning", {"text": "..."}) for thinking/reasoning chunks
      - ("content", {"text": "..."}) for text chunks
      - ("tool_calls", {"tool_calls": [...]}) when a complete tool call is assembled
    """
    kwargs = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }
    if tools:
        kwargs["tools"] = tools

    extra_body = {"enable_thinking": enable_thinking}
    kwargs["extra_body"] = extra_body

    response = client.chat.completions.create(**kwargs)

    # Accumulators for tool calls and reasoning
    tool_call_accumulators: dict[int, dict] = {}
    content_text = ""
    reasoning_text = ""  # Accumulate full reasoning for storage
    is_answering = False  # Track whether we've entered the response phase

    for chunk in response:
        delta = chunk.choices[0].delta if chunk.choices else None
        if delta is None:
            continue

        # Streaming reasoning/thinking content — only before response phase
        if hasattr(delta, "reasoning_content") and delta.reasoning_content is not None:
            reasoning_text += delta.reasoning_content
            if not is_answering:
                yield ("reasoning", {"text": delta.reasoning_content})
            # Do NOT continue — the transition chunk may also contain content

        # Streaming text content
        if delta.content is not None:
            if not is_answering:
                is_answering = True
            content_text += delta.content
            yield ("content", {"text": delta.content})

        # Streaming tool calls
        if delta.tool_calls:
            for tc in delta.tool_calls:
                index = tc.index
                if index not in tool_call_accumulators:
                    tool_call_accumulators[index] = {
                        "id": tc.id or "",
                        "type": tc.type or "function",
                        "function": {
                            "name": "",
                            "arguments": "",
                        },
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

    # After stream is done, yield accumulated reasoning (full text for storage)
    # and any accumulated tool calls
    if reasoning_text:
        yield ("reasoning_full", {"text": reasoning_text})
    if tool_call_accumulators:
        tool_calls = list(tool_call_accumulators.values())
        yield ("tool_calls", {"tool_calls": tool_calls})
