from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Conversation:
    """Manages message history for a single agent."""

    system_prompt: str = ""
    messages: list[dict] = field(default_factory=list)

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
        api_messages.extend(self.messages)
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
