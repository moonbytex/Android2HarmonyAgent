import json
import time
from pathlib import Path
from typing import Callable, Optional

from config.agent_profiles import AgentProfile, get_profile
from core.conversation import Conversation
from core.tools import execute_tool, get_tool_definitions
from utils.tokens import count_text, count_tool_calls


def _image_to_api_parts(result: dict) -> list:
    path = result.get("path", "")
    data = (result.get("data") or "").strip()
    if not data:
        return [{"type": "text", "text": f"Image unreadable: {path}"}]
    return [
        {"type": "text", "text": f"Image: {path}"},
        {
            "type": "image_url",
            "image_url": {"url": f"data:{result.get('mime', 'image/png')};base64,{data}"},
        },
    ]


def tool_result_to_api_content(result):
    """Normalize tool output to a string or OpenAI multimodal content list."""
    if isinstance(result, dict):
        if result.get("type") == "image":
            return _image_to_api_parts(result)
        if result.get("type") == "error":
            return result.get("content", "Error")
        if result.get("type") == "text":
            return result.get("content", "")
        return json.dumps(result, ensure_ascii=False)
    if isinstance(result, list):
        parts = []
        text_buf = []
        for item in result:
            if isinstance(item, dict) and item.get("type") == "image":
                if text_buf:
                    parts.append({"type": "text", "text": "\n".join(text_buf)})
                    text_buf = []
                parts.extend(_image_to_api_parts(item))
            else:
                text_buf.append(item if isinstance(item, str) else json.dumps(item, ensure_ascii=False))
        if text_buf:
            text = "\n".join(text_buf)
            if parts:
                parts.append({"type": "text", "text": text})
            else:
                return text
        return parts if parts else ""
    return result if isinstance(result, str) else str(result)


def _loggable_content(content):
    if isinstance(content, list):
        out = []
        last_path = ""
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                text = part.get("text") or ""
                if text.strip().lower().startswith("image:"):
                    last_path = text.split(":", 1)[1].strip()
                out.append(part)
            elif isinstance(part, dict) and part.get("type") == "image_url":
                out.append({
                    "type": "image_url",
                    "image_url": {"url": "[omitted base64]", "path": last_path},
                })
                last_path = ""
            elif isinstance(part, dict) and part.get("type") == "image":
                out.append({"type": "image", "path": part.get("path"), "data": "[omitted]"})
            else:
                out.append(part)
        return out
    return content


def is_retryable_llm_error(exc: BaseException) -> bool:
    name = type(exc).__name__
    if name in {"APITimeoutError", "APIConnectionError", "InternalServerError", "RateLimitError"}:
        return True
    text = str(exc).lower()
    return (
        "timed out" in text
        or "timeout" in text
        or "connection error" in text
        or "connection reset" in text
        or "peer closed" in text
        or "incomplete chunked" in text
        or "rate limit" in text
        or "throttl" in text
        or "429" in text
        or "quota" in text
    )


def is_rate_limit_error(exc: BaseException) -> bool:
    if type(exc).__name__ == "RateLimitError":
        return True
    text = str(exc).lower()
    return "429" in text or "throttl" in text or "quota" in text or "rate limit" in text


def retry_backoff_s(exc: BaseException, attempt: int) -> float:
    retry_after = getattr(exc, "retry_after", None)
    if retry_after is not None:
        try:
            return max(1.0, min(float(retry_after), 120.0))
        except (TypeError, ValueError):
            pass
    if is_rate_limit_error(exc):
        return min(20.0 * (2 ** (attempt - 1)), 120.0)
    return min(float(2 ** attempt), 16.0)


def repair_pending_tool_calls(conversation: Conversation) -> int:
    """If the last assistant message has tool_calls without results, inject placeholders."""
    messages = conversation.messages
    pending_ids = []
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if msg.get("role") == "tool":
            continue
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            answered = set()
            for later in messages[i + 1:]:
                if later.get("role") == "tool" and later.get("tool_call_id"):
                    answered.add(later["tool_call_id"])
            for tc in msg["tool_calls"]:
                tc_id = tc.get("id")
                if tc_id and tc_id not in answered:
                    pending_ids.append(tc_id)
        break
    for tc_id in pending_ids:
        conversation.add_tool_result(
            tc_id,
            "Interrupted: the tool did not finish. Retry the tool or continue.",
        )
    return len(pending_ids)


class BaseAgent:
    """Base agent with conversation management, tool execution, and run logging."""

    name: str = "base"
    system_prompt: str = ""
    temporary: bool = False

    def __init__(
        self,
        client,
        model_config,
        conversation: Conversation,
        work_dir: str = ".",
        dispatch_fn: Optional[Callable] = None,
        allowed_tools: Optional[list[str]] = None,
        project_name: str = "",
        version: str = "",
        run_store=None,
        profile: Optional[AgentProfile] = None,
        case: str = "",
    ):
        self.profile = profile or get_profile(self.name)
        self.client = client
        self.model_config = self.profile.merge_model(model_config)
        self.conversation = conversation
        self.work_dir = work_dir
        if hasattr(self.conversation, "work_dir"):
            self.conversation.work_dir = work_dir
        self.project_name = project_name
        self.version = version
        self.case = case
        self.run_store = run_store

        tools_filter = allowed_tools if allowed_tools is not None else self.profile.allowed_tools
        all_tools = get_tool_definitions()
        if tools_filter:
            self._tools = [t for t in all_tools if t["function"]["name"] in tools_filter]
        else:
            self._tools = all_tools

        self._dispatch_fn = dispatch_fn
        if run_store is not None:
            self._conv_log_path = run_store.messages_path(self.name, version, case)
        else:
            self._conv_log_path = Path(work_dir) / f"{self.name}_conversation.jsonl"
        self._system_logged = False
        self._send_message_interceptors = []
        self._custom_tools: dict[str, Callable] = {}
        self.update_list_md = self.name == "code_comprehension"
        self._round_index = 0

    @classmethod
    def create_fresh(
        cls,
        client,
        model_config,
        work_dir: str = ".",
        conversation=None,
        project_name: str = "",
        version: str = "",
        run_store=None,
        profile=None,
        case: str = "",
    ):
        return cls(
            client=client,
            model_config=model_config,
            conversation=conversation if conversation is not None else Conversation(),
            work_dir=work_dir,
            project_name=project_name,
            version=version,
            run_store=run_store,
            profile=profile,
            case=case,
        )

    def _log_conversation_entry(self, entry: dict):
        try:
            logged = dict(entry)
            if "content" in logged:
                logged["content"] = _loggable_content(logged["content"])
            with open(self._conv_log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(logged, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def register_send_message_interceptor(self, callback):
        def _wrap(agent_name: str, prompt: str, kind: str = "task"):
            ret = callback(agent_name, prompt, kind) if callback.__code__.co_argcount >= 3 else callback(agent_name, prompt)
            if isinstance(ret, tuple) and len(ret) == 2:
                return ret
            if isinstance(ret, bool):
                return (ret, None)
            return (False, None)

        self._send_message_interceptors.append(_wrap)

    def register_custom_tool(self, tool_name: str, tool_def: dict, handler: Callable):
        self._custom_tools[tool_name] = handler
        self._tools = self._tools + [tool_def]

    def register_dispatch_fn(self, fn: Callable, available_agents: list[str] = None):
        self._dispatch_fn = fn
        if available_agents is None:
            available_agents = list(self.profile.available_agents) or ["code_test"]
        send_tool = {
            "type": "function",
            "function": {
                "name": "send_message",
                "description": (
                    "Purpose: Send a task or version-end signal to another agent "
                    "(the only cross-agent channel). "
                    "When to use: ask code_test to test a version, ask code_test_executor "
                    "to run one case, or emit a version-end signal. "
                    "Caveats: include a short conclusion AND paths to spec files. "
                    "kind=signal for '{version} development complete' or '{version} repair limit reached, skip'; "
                    "the test agent does not run cases on a signal."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "agent_name": {
                            "type": "string",
                            "enum": available_agents,
                            "description": "Target agent name",
                        },
                        "prompt": {
                            "type": "string",
                            "description": "Task or signal text",
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["task", "signal"],
                            "description": "Defaults to task. Use signal for version completion / repair-limit skip.",
                        },
                    },
                    "required": ["agent_name", "prompt"],
                },
            },
        }
        self._tools = [t for t in self._tools if t["function"]["name"] != "send_message"] + [send_tool]

    def continue_run(self, on_text=None, on_reasoning=None, on_tool=None) -> str:
        final_text = ""
        max_iterations = 500
        for _ in range(max_iterations):
            api_messages = self.conversation.to_api_messages()
            retries = max(1, int(getattr(self.model_config, "max_retries", 2)) + 1)
            last_error = None
            for attempt in range(1, retries + 1):
                content_text = ""
                reasoning_content = ""
                tool_calls = []
                usage = {}
                t0 = time.perf_counter()
                try:
                    for chunk_type, data in self._stream(api_messages):
                        if chunk_type == "reasoning":
                            if on_reasoning:
                                on_reasoning(data["text"])
                        elif chunk_type == "reasoning_full":
                            reasoning_content = data["text"]
                        elif chunk_type == "content":
                            content_text += data["text"]
                            if on_text:
                                on_text(data["text"])
                        elif chunk_type == "tool_calls":
                            tool_calls = data["tool_calls"]
                        elif chunk_type == "usage":
                            usage = data
                    last_error = None
                    break
                except Exception as e:
                    last_error = e
                    if attempt >= retries or not is_retryable_llm_error(e):
                        raise
                    wait = retry_backoff_s(e, attempt)
                    print(
                        f"\n[Retry] {'rate limit/quota' if is_rate_limit_error(e) else 'LLM request'} "
                        f"failed ({e}); retry {attempt}/{retries - 1}, waiting {wait:.0f}s"
                    )
                    time.sleep(wait)

            if last_error is not None:
                raise last_error

            duration_ms = int((time.perf_counter() - t0) * 1000)
            self._round_index += 1
            if self.run_store is not None:
                output_tokens, reasoning_tokens = self._round_token_counts(
                    usage, content_text, reasoning_content, tool_calls
                )
                self.run_store.record_llm_round(
                    self.name,
                    self.version,
                    usage,
                    duration_ms,
                    self._round_index,
                    output_tokens=output_tokens,
                    reasoning_tokens=reasoning_tokens,
                    case=self.case,
                )

            if tool_calls:
                for i, tc in enumerate(tool_calls):
                    if not tc.get("id"):
                        tc["id"] = f"call_{self._round_index}_{i}"
                    tc.pop("index", None)
                assistant_msg = {
                    "role": "assistant",
                    "content": content_text if content_text else None,
                    "reasoning_content": reasoning_content if reasoning_content else None,
                    "tool_calls": tool_calls,
                }
                self.conversation.messages.append(assistant_msg)
                self._log_conversation_entry({
                    "role": "assistant",
                    "content": content_text if content_text else None,
                    "reasoning_content": reasoning_content if reasoning_content else None,
                    "tool_calls": tool_calls,
                })

                for tc in tool_calls:
                    tool_call_id = tc["id"]
                    fn_name = tc["function"]["name"]
                    try:
                        args = json.loads(tc["function"]["arguments"] or "{}")
                    except json.JSONDecodeError:
                        args = {}

                    if on_tool:
                        on_tool(fn_name, args)

                    tool_t0 = time.perf_counter()
                    ok = True
                    if fn_name == "send_message" and self._dispatch_fn:
                        intercepted = False
                        effective_prompt = args.get("prompt", "")
                        kind = args.get("kind") or "task"
                        for interceptor in self._send_message_interceptors:
                            handled, new_prompt = interceptor(args.get("agent_name", ""), effective_prompt, kind)
                            if handled:
                                intercepted = True
                                break
                            if new_prompt is not None:
                                effective_prompt = new_prompt
                        if intercepted:
                            result = "Version-end signal received."
                        else:
                            try:
                                result = self._dispatch_fn(
                                    args.get("agent_name", ""),
                                    effective_prompt,
                                    kind=kind,
                                    from_agent=self.name,
                                )
                            except TypeError:
                                result = self._dispatch_fn(args.get("agent_name", ""), effective_prompt)
                    elif fn_name in self._custom_tools:
                        result = self._custom_tools[fn_name](args)
                    else:
                        result = execute_tool(
                            fn_name,
                            args,
                            self.work_dir,
                            update_list_md=self.update_list_md,
                            project_name=self.project_name,
                        )
                    tool_ms = int((time.perf_counter() - tool_t0) * 1000)
                    if isinstance(result, dict) and result.get("type") == "error":
                        ok = False
                    if self.run_store is not None:
                        self.run_store.record_tool(
                            self.name, self.version, fn_name, tool_ms, ok=ok, case=self.case,
                        )

                    api_content = tool_result_to_api_content(result)
                    self.conversation.add_tool_result(tool_call_id, api_content)
                    self._log_conversation_entry({
                        "role": "tool",
                        "content": api_content,
                        "tool_call_id": tool_call_id,
                    })
                continue

            if content_text:
                self.conversation.add_message(
                    "assistant",
                    content_text,
                    reasoning_content=reasoning_content if reasoning_content else None,
                )
                self._log_conversation_entry({
                    "role": "assistant",
                    "content": content_text,
                    "reasoning_content": reasoning_content if reasoning_content else None,
                })
                final_text = content_text
            break

        return final_text

    def run(self, prompt: str, on_text=None, on_reasoning=None, on_tool=None) -> str:
        if self.conversation.system_prompt and not self._system_logged:
            self._log_conversation_entry({"role": "system", "content": self.conversation.system_prompt})
            self._system_logged = True
        self.conversation.add_message("user", prompt)
        self._log_conversation_entry({"role": "user", "content": prompt})
        if self.run_store is not None:
            self.run_store.emit("agent_started", agent=self.name, version=self.version or None, case=self.case or None)
        result = self.continue_run(on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool)
        if self.run_store is not None:
            self.run_store.emit("agent_finished", agent=self.name, version=self.version or None, case=self.case or None)
        return result

    def _round_token_counts(self, usage, content_text, reasoning_content, tool_calls) -> tuple:
        usage = usage or {}
        output = int(usage.get("completion_tokens") or 0)
        reasoning = int(usage.get("reasoning_tokens") or 0)
        if output <= 0:
            output = count_text(content_text or "") + count_tool_calls(tool_calls)
        if reasoning <= 0:
            reasoning = count_text(reasoning_content or "")
        return output, reasoning

    def _stream(self, messages: list[dict]):
        from utils.streaming import stream_response

        return stream_response(
            client=self.client,
            model=self.model_config.model,
            messages=messages,
            tools=self._tools,
            max_tokens=self.model_config.max_tokens,
            enable_thinking=self.model_config.enable_thinking,
            reasoning_effort=self.model_config.reasoning_effort,
        )
