"""Disk-backed experiment run: manifest, events, state, metrics, conversation logs."""

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

from runtime.events import append_event, utc_now

SPEC_SNAPSHOT_FILES = (
    "list.md",
    "DevSpec.md",
    "ImplSpec.md",
    "ProgSpec.md",
    "PageMap.md",
)
SPEC_SNAPSHOT_DIRS = (
    "FuncSpec",
    "TestSpec",
    "TestReport",
)


class RunStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.work_dir = self.root.parent.parent if self.root.parent.name == "_runs" else self.root.parent
        self.run_id = self.root.name
        self.events_path = self.root / "events.jsonl"
        self.manifest_path = self.root / "manifest.json"
        self.state_path = self.root / "state.json"
        self.metrics_path = self.root / "metrics.json"

    @classmethod
    def create(cls, work_dir: str, command: str, extra_manifest: Optional[dict] = None) -> "RunStore":
        work = Path(work_dir).resolve()
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        root = work / "_runs" / run_id
        root.mkdir(parents=True, exist_ok=True)
        (root / "agents").mkdir(exist_ok=True)
        (root / "artifacts").mkdir(exist_ok=True)
        store = cls(root)
        store.work_dir = work
        manifest = {
            "run_id": run_id,
            "command": command,
            "work_dir": str(work),
            "started_at": utc_now(),
            "status": "running",
        }
        if extra_manifest:
            manifest.update(extra_manifest)
        store.write_json(store.manifest_path, manifest)
        store.write_json(store.state_path, {
            "status": "running",
            "current_version": None,
            "phase": "init",
            "completed_versions": [],
            "version_status": {},
            "stack": [],
        })
        store.write_json(store.metrics_path, {"agents": {}, "versions": {}})
        store.emit("run_started", command=command)
        return store

    @classmethod
    def load(cls, root: Path) -> "RunStore":
        store = cls(Path(root))
        manifest = store.read_json(store.manifest_path, {})
        if manifest.get("work_dir"):
            store.work_dir = Path(manifest["work_dir"])
        return store

    @classmethod
    def latest_unfinished(cls, work_dir: str) -> Optional["RunStore"]:
        runs_root = Path(work_dir).resolve() / "_runs"
        if not runs_root.exists():
            return None
        for path in sorted((p for p in runs_root.iterdir() if p.is_dir()), reverse=True):
            store = cls.load(path)
            if store.load_state().get("status") != "finished":
                return store
        return None

    def emit(self, event: str, **fields) -> dict:
        return append_event(self.events_path, event, **fields)

    def write_json(self, path: Path, data: dict):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def read_json(self, path: Path, default=None):
        if not path.exists():
            return {} if default is None else default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {} if default is None else default

    def load_state(self) -> dict:
        return self.read_json(self.state_path, {})

    def save_state(self, **updates):
        state = self.load_state()
        state.update(updates)
        self.write_json(self.state_path, state)
        return state

    def load_metrics(self) -> dict:
        return self.read_json(self.metrics_path, {"agents": {}, "versions": {}})

    def save_metrics(self, metrics: dict):
        self.write_json(self.metrics_path, metrics)

    def mark_finished(self):
        self.save_state(status="finished", stack=[])
        manifest = self.read_json(self.manifest_path, {})
        manifest["status"] = "finished"
        manifest["finished_at"] = utc_now()
        self.write_json(self.manifest_path, manifest)
        self.emit("run_finished")

    def mark_analyzed(self):
        """Comprehension finished; generate should attach to this run instead of creating a new one."""
        self.save_state(status="analyzed", phase="comprehension")
        manifest = self.read_json(self.manifest_path, {})
        manifest["status"] = "analyzed"
        manifest["analyzed_at"] = utc_now()
        self.write_json(self.manifest_path, manifest)
        self.emit("run_analyzed")

    def continue_command(self, command: str):
        manifest = self.read_json(self.manifest_path, {})
        commands = list(manifest.get("commands") or [])
        prev = manifest.get("command")
        if prev and prev not in commands:
            commands.append(prev)
        if command not in commands:
            commands.append(command)
        manifest["commands"] = commands
        manifest["command"] = command
        manifest["status"] = "running"
        manifest["continued_at"] = utc_now()
        self.write_json(self.manifest_path, manifest)
        self.save_state(status="running")
        self.emit("run_continued", command=command)

    def awaiting_generate(self) -> bool:
        state = self.load_state()
        status = state.get("status")
        phase = state.get("phase")
        completed = state.get("completed_versions") or []
        if status == "analyzed":
            return True
        if status in ("running", "paused") and phase in ("comprehension", "init") and not completed:
            return True
        return False

    @classmethod
    def latest(cls, work_dir: str) -> Optional["RunStore"]:
        runs_root = Path(work_dir).resolve() / "_runs"
        if not runs_root.exists():
            return None
        paths = sorted((p for p in runs_root.iterdir() if p.is_dir()), reverse=True)
        return cls.load(paths[0]) if paths else None

    def mark_paused(self):
        self.save_state(status="paused")
        self.emit("run_paused")

    def agent_dir(self, agent_name: str, version: str = "", case: str = "") -> Path:
        path = self.root / "agents" / agent_name
        if version:
            path = path / version
        if case:
            path = path / case
        path.mkdir(parents=True, exist_ok=True)
        return path

    def messages_path(self, agent_name: str, version: str = "", case: str = "") -> Path:
        return self.agent_dir(agent_name, version, case) / "messages.jsonl"

    def spans_path(self, agent_name: str, version: str = "", case: str = "") -> Path:
        return self.agent_dir(agent_name, version, case) / "spans.jsonl"

    def push_stack(self, frame: dict):
        state = self.load_state()
        stack = list(state.get("stack") or [])
        stack.append(frame)
        self.save_state(stack=stack)
        return stack

    def pop_stack(self) -> Optional[dict]:
        state = self.load_state()
        stack = list(state.get("stack") or [])
        frame = stack.pop() if stack else None
        self.save_state(stack=stack)
        return frame

    def record_llm_round(
        self,
        agent_name: str,
        version: str,
        usage: dict,
        duration_ms: int,
        round_index: int,
        output_tokens: int = 0,
        reasoning_tokens: int = 0,
    ):
        usage = usage or {}
        self.emit(
            "llm_round",
            agent=agent_name,
            version=version or None,
            round=round_index,
            duration_ms=duration_ms,
            output_tokens=int(output_tokens or 0),
            reasoning_tokens=int(reasoning_tokens or 0),
        )
        metrics = self.load_metrics()
        bucket = metrics.setdefault("agents", {}).setdefault(agent_name, _empty_agent_metrics())
        bucket["llm_rounds"] = bucket.get("llm_rounds", 0) + 1
        bucket["wall_ms"] = bucket.get("wall_ms", 0) + int(duration_ms or 0)
        bucket["output_tokens"] = bucket.get("output_tokens", 0) + int(output_tokens or 0)
        bucket["reasoning_tokens"] = bucket.get("reasoning_tokens", 0) + int(reasoning_tokens or 0)
        self.save_metrics(metrics)
        span = {
            "ts": utc_now(),
            "type": "llm_round",
            "round": round_index,
            "duration_ms": duration_ms,
            "output_tokens": int(output_tokens or 0),
            "reasoning_tokens": int(reasoning_tokens or 0),
            "usage": usage,
        }
        _append_jsonl(self.spans_path(agent_name, version), span)

    def record_context(self, agent_name: str, context_tokens: int):
        """Overwrite context length with the current messages token count."""
        metrics = self.load_metrics()
        bucket = metrics.setdefault("agents", {}).setdefault(agent_name, _empty_agent_metrics())
        n = int(context_tokens or 0)
        bucket["context_tokens"] = n
        self.save_metrics(metrics)

    def record_tool(self, agent_name: str, version: str, tool_name: str, duration_ms: int, ok: bool = True):
        self.emit(
            "tool_finished",
            agent=agent_name,
            version=version or None,
            tool=tool_name,
            duration_ms=duration_ms,
            ok=ok,
        )
        metrics = self.load_metrics()
        bucket = metrics.setdefault("agents", {}).setdefault(agent_name, _empty_agent_metrics())
        bucket["tool_calls"] = bucket.get("tool_calls", 0) + 1
        self.save_metrics(metrics)
        _append_jsonl(self.spans_path(agent_name, version), {
            "ts": utc_now(),
            "type": "tool",
            "tool": tool_name,
            "duration_ms": duration_ms,
            "ok": ok,
        })

    def snapshot_artifacts(self, label: str):
        dest = self.root / "artifacts" / label
        dest.mkdir(parents=True, exist_ok=True)
        copied = []
        for name in SPEC_SNAPSHOT_FILES:
            src = self.work_dir / name
            if src.is_file():
                shutil.copy2(src, dest / name)
                copied.append(name)
        for name in SPEC_SNAPSHOT_DIRS:
            src = self.work_dir / name
            if src.is_dir():
                target = dest / name
                if target.exists():
                    shutil.rmtree(target)
                shutil.copytree(src, target)
                copied.append(name + "/")
        self.emit("artifact_snapshot", label=label, files=copied)
        return dest


def _empty_agent_metrics() -> dict:
    return {
        "wall_ms": 0,
        "llm_rounds": 0,
        "context_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "tool_calls": 0,
    }


def _append_jsonl(path: Path, record: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
