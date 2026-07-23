import json
from pathlib import Path
from typing import Callable, Optional

from core.conversation import Conversation
from core.tools import execute_tool, get_tool_definitions


class BaseAgent:
    """Base agent with conversation management and tool execution."""

    name: str = "base"
    system_prompt: str = ""

    def __init__(
        self,
        client,
        model_config,
        conversation: Conversation,
        work_dir: str = ".",
        dispatch_fn: Optional[Callable[[str, str], str]] = None,
        allowed_tools: Optional[list[str]] = None,
    ):
        self.client = client
        self.model_config = model_config
        self.conversation = conversation
        self.work_dir = work_dir
        all_tools = get_tool_definitions()
        if allowed_tools is not None:
            self._tools = [t for t in all_tools if t["function"]["name"] in allowed_tools]
        else:
            self._tools = all_tools
        self._dispatch_fn = dispatch_fn  # callable(agent_name, prompt) -> str
        # Conversation log file path for incremental JSONL persistence
        self._conv_log_path = Path(work_dir) / f"{self.name}_conversation.jsonl"
        # Track whether system prompt has been logged to JSONL
        self._system_logged = False
        # Interceptors for send_message tool calls: list of callable(agent_name, prompt) -> bool
        self._send_message_interceptors = []
        # Custom tools registered dynamically: dict[tool_name] -> handler callable
        self._custom_tools: dict[str, Callable] = {}

    def _log_conversation_entry(self, entry: dict):
        """Append a single conversation entry to the JSONL file immediately."""
        try:
            with open(self._conv_log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:
            pass  # Silently ignore logging failures so they don't break the run

    def register_send_message_interceptor(self, callback):
        """Register a callback invoked before dispatching send_message.

        The callback receives (agent_name, prompt) and returns True if it
        handled the interception (e.g. cleared the target agent's context).
        """
        self._send_message_interceptors.append(callback)

    def register_custom_tool(self, tool_name: str, tool_def: dict, handler: Callable[[dict], str]):
        """Register a custom tool that can be called by the LLM.

        Args:
            tool_name: Name of the tool (will appear in LLM's tool list)
            tool_def: OpenAI function-calling format tool definition
            handler: Handler function that receives args dict and returns string result
        """
        self._custom_tools[tool_name] = handler
        self._tools = self._tools + [tool_def]

    def register_dispatch_fn(self, fn: Callable[[str, str], str], available_agents: list[str] = None):
        """Register a function to send messages to other agents.

        Args:
            fn: Dispatch function callable(agent_name, prompt) -> str
            available_agents: List of agent names this agent can send messages to.
                              Defaults to ["code_comprehension", "code_test"].
        """
        self._dispatch_fn = fn
        if available_agents is None:
            available_agents = ["code_comprehension", "code_test"]
        # Inject send_message tool into tool definitions
        send_tool = {
            "type": "function",
            "function": {
                "name": "send_message",
                "description": "Send a message/task to another agent. Use this to delegate work to sub-agents.",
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
                            "description": "The task or message to send to the agent",
                        },
                    },
                    "required": ["agent_name", "prompt"],
                },
            },
        }
        self._tools = self._tools + [send_tool]

    def continue_run(self, on_text=None, on_reasoning=None, on_tool=None) -> str:
        """Resume the tool-calling loop from the existing conversation history.

        Unlike `run()`, this does NOT add a new user message — it simply
        continues from wherever the previous conversation left off.
        Used when restoring a conversation from a saved JSONL file.
        """
        final_text = ""

        max_iterations = 500
        for _ in range(max_iterations):
            api_messages = self.conversation.to_api_messages()
            content_text = ""
            reasoning_content = ""  # Accumulate reasoning for storage
            tool_calls = []

            for chunk_type, data in self._stream(api_messages):
                if chunk_type == "reasoning":
                    chunk_text = data["text"]
                    if on_reasoning:
                        on_reasoning(chunk_text)
                elif chunk_type == "reasoning_full":
                    # Full reasoning text for storage in conversation history
                    reasoning_content = data["text"]
                elif chunk_type == "content":
                    chunk_text = data["text"]
                    content_text += chunk_text
                    if on_text:
                        on_text(chunk_text)
                elif chunk_type == "tool_calls":
                    tool_calls = data["tool_calls"]

            if tool_calls:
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
                        args = json.loads(tc["function"]["arguments"])
                    except json.JSONDecodeError:
                        args = {}

                    if on_tool:
                        on_tool(fn_name, args)

                    if fn_name == "send_message" and self._dispatch_fn:
                        # Run interceptors before dispatch (e.g. clear target agent context)
                        intercepted = False
                        for interceptor in self._send_message_interceptors:
                            if interceptor(args["agent_name"], args["prompt"]):
                                intercepted = True
                                break
                        if intercepted:
                            result = "版本开发完毕信号已收到，测试智能体上下文已清理，准备接受新版本测试任务。"
                        else:
                            result = self._dispatch_fn(args["agent_name"], args["prompt"])
                    elif fn_name in self._custom_tools:
                        # Execute custom tool handler
                        result = self._custom_tools[fn_name](args)
                    else:
                        result = execute_tool(fn_name, args, self.work_dir)

                    # Handle multimodal image response
                    if isinstance(result, dict) and result.get("type") == "image":
                        # Build multimodal content for tool message
                        multimodal_content = [
                            {"type": "text", "text": f"图片 {result['path']} 已读取"},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{result['mime']};base64,{result['data']}"}
                            }
                        ]
                        self.conversation.add_tool_result(tool_call_id, multimodal_content)
                        self._log_conversation_entry({"role": "tool", "content": multimodal_content, "tool_call_id": tool_call_id})
                    elif isinstance(result, dict) and result.get("type") == "error":
                        self.conversation.add_tool_result(tool_call_id, result["content"])
                        self._log_conversation_entry({"role": "tool", "content": result["content"], "tool_call_id": tool_call_id})
                    else:
                        self.conversation.add_tool_result(tool_call_id, result)
                        self._log_conversation_entry({"role": "tool", "content": result, "tool_call_id": tool_call_id})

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
        """Execute a full tool-calling loop with streaming output.

        Args:
            prompt: User message to process
            on_text: Optional callback(chunk_text) for streaming text display
            on_reasoning: Optional callback(chunk_text) for streaming reasoning display
            on_tool: Optional callback(tool_name, args) called before executing each tool

        Returns:
            Final text response from the model
        """
        # Log system prompt on first run if not yet logged
        if self.conversation.system_prompt and not self._system_logged:
            self._log_conversation_entry({"role": "system", "content": self.conversation.system_prompt})
            self._system_logged = True
        self.conversation.add_message("user", prompt)
        self._log_conversation_entry({"role": "user", "content": prompt})
        return self.continue_run(on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool)

    def _stream(self, messages: list[dict]):
        """Wrapper around the streaming utility."""
        from utils.streaming import stream_response

        return stream_response(
            client=self.client,
            model=self.model_config.model,
            messages=messages,
            tools=self._tools,
            temperature=self.model_config.temperature,
            max_tokens=self.model_config.max_tokens,
            enable_thinking=self.model_config.enable_thinking,
        )
