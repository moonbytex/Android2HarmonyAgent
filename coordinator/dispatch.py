"""send_message router: persistent vs temporary agents, envelopes, version signals."""

import json
import re
from typing import Optional

from coordinator.tools_registry import create_temp_agent, is_temp_agent
from runtime.mailbox import AgentMessage, new_message_id, parse_version_signal

_TC_RE = re.compile(r"TC-\d+", re.I)

SIGNAL_ACK = "Version-end signal received."


def format_tool_args(args: dict) -> str:
    formatted = {}
    for k, v in args.items():
        if isinstance(v, str) and len(v) > 120:
            formatted[k] = v[:120] + "..."
        else:
            formatted[k] = v
    return json.dumps(formatted, ensure_ascii=False, indent=2)


class StreamCallbacks:
    def __init__(self):
        self._reasoning_started = False

    def reset(self):
        self._reasoning_started = False

    def on_reasoning(self, chunk: str):
        if not self._reasoning_started:
            print("\n[Thinking]\n", end="", flush=True)
            self._reasoning_started = True
        print(chunk, end="", flush=True)

    def on_text(self, chunk: str):
        if self._reasoning_started:
            print("\n[Response]\n", end="", flush=True)
            self._reasoning_started = False
        print(chunk, end="", flush=True)

    def on_tool(self, tool_name: str, args: dict):
        print(f"\n\n[Tool Call] {tool_name} {format_tool_args(args)}\n", end="", flush=True)

    def kwargs(self) -> dict:
        return {"on_text": self.on_text, "on_reasoning": self.on_reasoning, "on_tool": self.on_tool}


class DispatchRouter:
    def __init__(self, client, model_config, work_dir: str, stream: StreamCallbacks, orchestrator=None):
        self._client = client
        self._model_config = model_config
        self._work_dir = work_dir
        self._stream = stream
        self._persistent: dict = {}
        self.orchestrator = orchestrator

    def register_persistent(self, agent_name: str, agent):
        self._persistent[agent_name] = agent

    def get_persistent(self, agent_name: str):
        return self._persistent.get(agent_name)

    def persistent_names(self) -> list:
        return list(self._persistent.keys())

    def send(
        self,
        agent_name: str,
        prompt: str,
        kind: str = "task",
        from_agent: str = "",
        artifacts: Optional[list] = None,
    ) -> str:
        msg = AgentMessage(
            id=new_message_id(),
            from_agent=from_agent or "unknown",
            to_agent=agent_name,
            kind=kind or "task",
            prompt=prompt,
            artifacts=list(artifacts or []),
        )
        store = getattr(self.orchestrator, "run_store", None) if self.orchestrator else None
        if store is not None:
            store.emit(
                "message_sent",
                message_id=msg.id,
                from_agent=msg.from_agent,
                to_agent=msg.to_agent,
                kind=msg.kind,
            )

        if msg.is_signal():
            result = self._handle_signal(msg)
            if store is not None:
                store.emit("message_received", message_id=msg.id, to_agent=agent_name, kind="signal")
            return result

        version = ""
        if self.orchestrator is not None:
            version = getattr(self.orchestrator, "current_version", "") or ""

        if store is not None:
            store.push_stack({
                "agent": agent_name,
                "from_agent": msg.from_agent,
                "kind": msg.kind,
                "version": version,
                "message_id": msg.id,
            })

        try:
            if is_temp_agent(agent_name):
                print(f"\n  [Spawning temporary {agent_name}]")
                case = ""
                m = _TC_RE.search(prompt or "")
                if m:
                    case = m.group(0).upper()
                project_name = ""
                if self.orchestrator is not None:
                    project_name = getattr(self.orchestrator, "project_name", "") or ""
                agent = create_temp_agent(
                    agent_name,
                    self._client,
                    self._model_config,
                    self._work_dir,
                    project_name=project_name,
                    version=version,
                    run_store=store,
                    case=case,
                )
                if agent is None:
                    return f"Error: Failed to create temporary agent '{agent_name}'"
                self._stream.reset()
                result = agent.run(prompt, **self._stream.kwargs())
                print(f"\n  [{agent_name} completed]")
            else:
                agent = self._persistent.get(agent_name)
                if agent is None:
                    return f"Error: Unknown agent '{agent_name}'. Available: {self.persistent_names()}"
                print(f"\n  [Dispatching to {agent_name}]")
                self._stream.reset()
                result = agent.run(prompt, **self._stream.kwargs())
                print(f"\n  [{agent_name} responded]\n")
        finally:
            if store is not None:
                store.pop_stack()

        if store is not None:
            store.emit("message_received", message_id=msg.id, to_agent=agent_name, kind=msg.kind)
        return result

    def _handle_signal(self, msg: AgentMessage) -> str:
        parsed = parse_version_signal(msg.prompt)
        if parsed is None:
            return SIGNAL_ACK
        version, status = parsed
        print(f"\n  [Version signal] {version} -> {status}")
        if self.orchestrator is not None:
            self.orchestrator.on_version_signal(version, status)
        return SIGNAL_ACK
