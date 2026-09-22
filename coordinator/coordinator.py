"""Coordinator: run lifecycle, always_create Harmony project, version loop, resume."""

import os
import re
from pathlib import Path

from agents.base_agent import repair_pending_tool_calls
from agents.code_comprehension import CodeComprehensionAgent
from agents.code_generation import CodeGenerationAgent
from agents.code_test import CodeTestAgent
from config import agent_config
from config.agent_profiles import get_profile
from config.model_config import ModelConfig, create_client
from coordinator import conversation_io
from coordinator.dispatch import DispatchRouter, StreamCallbacks
from core.conversation import Conversation, ConversationManager
from runtime.harmony import archive_existing_harmony, create_harmony_project, guess_bundle_name
from runtime.mailbox import parse_version_signal
from runtime.preflight import find_android_dir, preflight
from runtime.run_store import RunStore
from runtime.spec_gate import validate_comprehension_artifacts

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def get_project_name(work_dir: str) -> str:
    android = find_android_dir(work_dir)
    if android is None:
        return Path(work_dir).name
    name = android.name
    if name.lower().endswith("_android"):
        return name[: -len("_android")]
    return name


def get_versions_from_devspec(work_dir: str) -> list:
    devspec = Path(work_dir) / "DevSpec.md"
    if not devspec.exists():
        return ["V1.0"]
    versions = []
    with open(devspec, "r", encoding="utf-8") as f:
        for line in f:
            m = re.match(r"^##\s+(V[\d.]+)\b", line)
            if m:
                versions.append(m.group(1))
    return versions if versions else ["V1.0"]


class Orchestrator:
    def __init__(self, model_config: ModelConfig, work_dir: str = ".", run_store: RunStore = None):
        self.model_config = model_config
        self.client = create_client(model_config)
        self.work_dir = str(Path(work_dir).resolve())
        self.project_name = get_project_name(self.work_dir)
        agent_config.reset_with(project_name=self.project_name, work_dir=self.work_dir)

        self.conv_manager = ConversationManager()
        self.stream = StreamCallbacks()
        self.router = DispatchRouter(self.client, model_config, self.work_dir, self.stream, orchestrator=self)
        self.run_store = run_store
        self.current_version = None
        self._last_signal = None  # (version, status)

        self.comprehension_agent = None
        self.generation_agent = None
        self.test_agent = None

        self._init_persistent_agents()

    def _init_persistent_agents(self):
        self.comprehension_agent = CodeComprehensionAgent(
            client=self.client,
            model_config=self.model_config,
            conversation=self.conv_manager.create_conversation("comprehension"),
            work_dir=self.work_dir,
            project_name=self.project_name,
            run_store=self.run_store,
            profile=get_profile("code_comprehension"),
        )
        self.generation_agent = CodeGenerationAgent(
            client=self.client,
            model_config=self.model_config,
            conversation=self.conv_manager.create_conversation("generation"),
            work_dir=self.work_dir,
            project_name=self.project_name,
            run_store=self.run_store,
            profile=get_profile("code_generation"),
        )
        self.test_agent = CodeTestAgent(
            client=self.client,
            model_config=self.model_config,
            conversation=self.conv_manager.create_conversation("test"),
            work_dir=self.work_dir,
            project_name=self.project_name,
            run_store=self.run_store,
            profile=get_profile("code_test"),
        )
        self.router.register_persistent("code_comprehension", self.comprehension_agent)
        self.router.register_persistent("code_generation", self.generation_agent)
        self.router.register_persistent("code_test", self.test_agent)
        self._wire_generation_agent()
        self.test_agent.register_dispatch_fn(
            self.router.send,
            available_agents=["code_test_executor"],
        )

    def attach_run_store(self, store: RunStore):
        self.run_store = store
        os.environ["A2H_RUN_DIR"] = str(store.root)
        os.environ["A2H_PROJECT_NAME"] = self.project_name
        for agent in (self.comprehension_agent, self.generation_agent, self.test_agent):
            if agent is None:
                continue
            agent.run_store = store
            agent._conv_log_path = store.messages_path(agent.name, agent.version, agent.case)

    def _wire_generation_agent(self):
        self.generation_agent.register_dispatch_fn(
            self.router.send, available_agents=["code_test"]
        )

    def _create_fresh_generation_agent(self, version: str):
        agent = CodeGenerationAgent.create_fresh(
            client=self.client,
            model_config=self.model_config,
            work_dir=self.work_dir,
            project_name=self.project_name,
            version=version,
            run_store=self.run_store,
            profile=get_profile("code_generation"),
        )
        self.generation_agent = agent
        self.router.register_persistent("code_generation", agent)
        self._wire_generation_agent()
        return agent

    def _reset_test_agent(self, version: str):
        agent = CodeTestAgent.create_fresh(
            client=self.client,
            model_config=self.model_config,
            work_dir=self.work_dir,
            project_name=self.project_name,
            version=version,
            run_store=self.run_store,
            profile=get_profile("code_test"),
        )
        self.test_agent = agent
        self.router.register_persistent("code_test", agent)
        self.test_agent.register_dispatch_fn(
            self.router.send,
            available_agents=["code_test_executor"],
        )
        return agent

    def on_version_signal(self, version: str, status: str):
        self._last_signal = (version, status)
        if self.run_store is not None:
            state = self.run_store.load_state()
            vs = dict(state.get("version_status") or {})
            vs[version] = status
            completed = list(state.get("completed_versions") or [])
            if version not in completed:
                completed.append(version)
            self.run_store.save_state(version_status=vs, completed_versions=completed)
            self.run_store.snapshot_artifacts(f"after_{version}")
        print(f"\n  [Archived version {version} as {status}]")

    def _run_kwargs(self, on_text, on_reasoning, on_tool) -> dict:
        if on_text is None and on_reasoning is None and on_tool is None:
            return self.stream.kwargs()
        return {"on_text": on_text, "on_reasoning": on_reasoning, "on_tool": on_tool}

    def dispatch_to(self, agent_name: str, prompt: str, on_text=None, on_reasoning=None, on_tool=None) -> str:
        if on_text is None and on_reasoning is None and on_tool is None:
            self.stream.reset()
            return self.router.send(agent_name, prompt, kind="task", from_agent="user")
        agent = self.router.get_persistent(agent_name)
        if agent is None:
            return f"Error: Unknown agent '{agent_name}'. Available: {self.router.persistent_names()}"
        return agent.run(prompt, on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool)

    def get_agent(self, agent_name: str):
        return self.router.get_persistent(agent_name)

    def always_create_harmony(self) -> dict:
        store = self.run_store
        dest = store.root / "harmony_prev" if store is not None else Path(self.work_dir) / "_harmony_prev"
        archived = archive_existing_harmony(self.work_dir, self.project_name, dest)
        bundle = guess_bundle_name(self.work_dir, self.project_name)
        print(f"\n[always_create] archived_old={archived} bundle={bundle}")
        result = create_harmony_project(self.work_dir, self.project_name, bundle_name=bundle)
        if store is not None:
            store.emit(
                "harmony_created",
                bundle_name=bundle,
                exit_code=result.get("exit_code"),
                archived_old=archived,
            )
            manifest = store.read_json(store.manifest_path, {})
            manifest["harmony_create"] = {
                "bundle_name": bundle,
                "api_level": 24,
                "archived_old": archived,
                "exit_code": result.get("exit_code"),
            }
            store.write_json(store.manifest_path, manifest)
        if result.get("exit_code") not in (0, None):
            raise RuntimeError("devecocli create failed:\n" + str(result))
        return result

    def run_comprehension(self, on_text=None, on_reasoning=None, on_tool=None) -> str:
        script_path = (PROJECT_ROOT / "scripts" / "generate_image_intros.py").as_posix()
        work_posix = Path(self.work_dir).resolve().as_posix()
        prompt = f"""Please analyze '{self.project_name}_Android/' and follow the system prompt.
- Project name: {self.project_name}
- Android project: {self.project_name}_Android/
- Screenshot directory: Android_images/
- Screenshot-intro program: python "{script_path}" --work-dir "{work_posix}"
- Outputs: list.md, FuncSpec/, DevSpec.md"""
        print(f"\n[Prompt to code_comprehension]\n{prompt}")
        if self.run_store is not None:
            self.run_store.save_state(phase="comprehension")
        result = self.dispatch_to(
            "code_comprehension",
            prompt,
            on_text=on_text,
            on_reasoning=on_reasoning,
            on_tool=on_tool,
        )
        if self.run_store is not None:
            self.run_store.snapshot_artifacts("after_comprehension")
        return result

    def run_version_loop(self, on_text=None, on_reasoning=None, on_tool=None, resume: bool = False) -> str:
        run_kwargs = self._run_kwargs(on_text, on_reasoning, on_tool)
        versions = get_versions_from_devspec(self.work_dir)
        start_index = 0
        if resume:
            resume_version = self._first_incomplete_version(versions)
            if resume_version is None:
                print("\n[续跑] 所有版本均已完成，无需续跑。")
                return ""
            start_index = versions.index(resume_version)
            print(f"\n[续跑] 从 {resume_version} 继续")

        all_results = []
        for version in versions[start_index:]:
            print(f"\n{'=' * 60}")
            print(f"  === 开始版本: {version} ===")
            print(f"{'=' * 60}")
            self.current_version = version
            self._last_signal = None
            if self.run_store is not None:
                self.run_store.save_state(current_version=version, phase="generation", status="running")
                self.run_store.emit("version_started", version=version)

            resumed_here = resume and version == versions[start_index] and self._try_resume_generation(version, run_kwargs)
            if resumed_here:
                result = resumed_here
            else:
                self._create_fresh_generation_agent(version)
                self._reset_test_agent(version)
                prompt = f"""Please implement {version}.
- Project name: {self.project_name}
- HarmonyOS project: {self.project_name}_Harmony/
- Reference docs: DevSpec.md, FuncSpec/, ImplSpec.md, ProgSpec.md, list.md
- Current version: {version}

When finished, send_message(kind=signal) with "{version} development complete", and repeat that sentence in the final reply."""
                result = self.generation_agent.run(prompt, **run_kwargs)

            status = self._version_end_status(version, result)
            all_results.append(result)
            if status == "skipped":
                print(f"\n  [版本 {version} 达修复上限，跳过]")
            elif status == "completed":
                print(f"\n  [版本 {version} 开发完成]")
            else:
                print(f"\n  [版本 {version} 结束（未检测到完成信号）]")
            if self.run_store is not None:
                self.run_store.emit("version_completed" if status != "skipped" else "version_skipped", version=version)

        if self.run_store is not None:
            self.run_store.mark_finished()
        print(f"\n{'=' * 60}")
        print("  所有版本开发完成")
        print(f"{'=' * 60}")
        return "\n".join(all_results)

    def _version_end_status(self, version: str, result: str) -> str:
        if self._last_signal and self._last_signal[0] == version:
            return self._last_signal[1]
        parsed = parse_version_signal(result or "")
        if parsed and parsed[0] == version:
            self.on_version_signal(parsed[0], parsed[1])
            return parsed[1]
        if self.run_store is not None:
            vs = (self.run_store.load_state().get("version_status") or {}).get(version)
            if vs:
                return vs
        return "unknown"

    def _first_incomplete_version(self, versions: list):
        done = set()
        if self.run_store is not None:
            done = set(self.run_store.load_state().get("completed_versions") or [])
        for version in versions:
            if version not in done:
                return version
        return None

    def _try_resume_generation(self, version: str, run_kwargs: dict):
        if self.run_store is None:
            return None
        path = self.run_store.messages_path("code_generation", version)
        if not path.exists() or path.stat().st_size == 0:
            return None
        self._create_fresh_generation_agent(version)
        self._reset_test_agent(version)
        loaded = conversation_io.load_conversation_from_jsonl(self.generation_agent, path)
        if not loaded:
            return None
        n = repair_pending_tool_calls(self.generation_agent.conversation)
        if n:
            print(f"\n  [续跑] 补了 {n} 条中断的 tool 结果")
            for entry_missing in range(n):
                last = self.generation_agent.conversation.messages[-1]
                if last.get("role") == "tool":
                    self.generation_agent._log_conversation_entry(last)
        print(f"\n  [续跑] continue_run code_generation {version}")
        return self.generation_agent.continue_run(**run_kwargs)


def start_run(orchestrator: Orchestrator, command: str) -> RunStore:
    extra = {
        "project_name": orchestrator.project_name,
        "model": orchestrator.model_config.model,
        "enable_thinking": orchestrator.model_config.enable_thinking,
        "reasoning_effort": orchestrator.model_config.reasoning_effort,
        "base_url": orchestrator.model_config.base_url,
    }
    store = RunStore.create(orchestrator.work_dir, command, extra_manifest=extra)
    orchestrator.attach_run_store(store)
    # recreate agents so log paths point at the new run
    orchestrator._init_persistent_agents()
    return store


def ensure_preflight(work_dir: str, api_key: str, require_deveco: bool, require_emulator: bool):
    errors = preflight(
        work_dir,
        api_key=api_key,
        require_api_key=True,
        require_deveco=require_deveco,
        require_emulator=require_emulator,
    )
    if errors:
        raise RuntimeError("Preflight failed:\n- " + "\n- ".join(errors))
