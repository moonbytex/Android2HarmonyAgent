"""
Multi-Agent Android-to-HarmonyOS Conversion System

Usage:
  python main.py --work-dir DIR [--api-key KEY] [--model MODEL] [--reuse]
"""

import argparse
import os
from pathlib import Path

from config.model_config import ModelConfig
from typing import Optional

from coordinator.conversation_io import load_conversation_from_jsonl
from coordinator.coordinator import (
    Orchestrator,
    ensure_preflight,
    start_run,
)
from runtime.run_store import RunStore
from runtime.spec_gate import validate_comprehension_artifacts


def create_banner():
    return (
        "=============================================================\n"
        "  Android-to-HarmonyOS Multi-Agent Conversion System\n"
        "=============================================================\n"
        "Commands:\n"
        "  convert            - Full workflow: analyze -> generate (with test iteration)\n"
        "  analyze            - Run code comprehension agent only\n"
        "  generate           - Run code generation agent only\n"
        "  quit / exit        - Exit the program\n"
        "============================================================="
    )


def _print_spec_gate(work_dir: str, hard: bool) -> bool:
    errors = validate_comprehension_artifacts(work_dir)
    if not errors:
        print("\n[Spec gate] PASS")
        return True
    print("\n[Spec gate] FAIL:")
    for e in errors:
        print(f"  - {e}")
    if hard:
        print("Aborting version loop until comprehension artifacts are complete.")
    return False


def _attach_store(orchestrator: Orchestrator, store: RunStore) -> RunStore:
    orchestrator.attach_run_store(store)
    orchestrator._init_persistent_agents()
    comp_path = store.messages_path("code_comprehension")
    if comp_path.exists():
        load_conversation_from_jsonl(orchestrator.comprehension_agent, comp_path)
    return store


def _resume_store(orchestrator: Orchestrator) -> Optional[RunStore]:
    store = RunStore.latest_unfinished(orchestrator.work_dir)
    if store is None:
        return None
    print(f"\n[续跑] 使用 run {store.run_id}")
    return _attach_store(orchestrator, store)


def run_interactive(orchestrator: Orchestrator, reuse: bool = False):
    print(create_banner())

    while True:
        try:
            user_input = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting...")
            break

        if not user_input:
            continue
        if user_input.lower() in ("quit", "exit", "q"):
            print("Goodbye!")
            break

        command = user_input.lower().split()[0]
        _reasoning_started = [False]

        def on_reasoning(chunk: str):
            if not _reasoning_started[0]:
                print("\n[Thinking]\n", end="", flush=True)
                _reasoning_started[0] = True
            print(chunk, end="", flush=True)

        def on_text(chunk: str):
            if _reasoning_started[0]:
                print("\n[Response]\n", end="", flush=True)
                _reasoning_started[0] = False
            print(chunk, end="", flush=True)

        def on_tool(tool_name: str, args: dict):
            from coordinator.dispatch import format_tool_args

            print(f"\n\n[Tool Call] {tool_name} {format_tool_args(args)}\n", end="", flush=True)

        stream = dict(on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool)
        api_key = orchestrator.model_config.resolved_api_key()

        try:
            if command == "convert":
                if reuse:
                    store = _resume_store(orchestrator)
                    if store is None:
                        print("[续跑] 没有未完成的 run，改为新 run。")
                        reuse = False
                if not reuse:
                    ensure_preflight(
                        orchestrator.work_dir, api_key, require_deveco=True, require_emulator=False
                    )
                    start_run(orchestrator, "convert")
                    print("\n--- Phase 1: Code Comprehension ---")
                    orchestrator.run_comprehension(**stream)
                    print("\n\n[Comprehension done]")
                    if not _print_spec_gate(orchestrator.work_dir, hard=True):
                        continue
                    print("\n--- Creating empty HarmonyOS project (devecocli create) ---")
                    orchestrator.always_create_harmony()
                else:
                    ensure_preflight(
                        orchestrator.work_dir, api_key, require_deveco=True, require_emulator=False
                    )
                    if not _print_spec_gate(orchestrator.work_dir, hard=True):
                        continue
                    harmony = Path(orchestrator.work_dir) / f"{orchestrator.project_name}_Harmony"
                    if not harmony.exists():
                        print("\n[续跑] 鸿蒙工程不存在，执行 devecocli create")
                        orchestrator.always_create_harmony()
                print("\n--- Phase 2: Version Loop ---")
                orchestrator.run_version_loop(**stream, resume=reuse)
                print("\n\n[All versions complete]")

            elif command == "analyze":
                ensure_preflight(
                    orchestrator.work_dir, api_key, require_deveco=False, require_emulator=False
                )
                start_run(orchestrator, "analyze")
                print("\n[Code Comprehension Agent]")
                result = orchestrator.run_comprehension(**stream)
                if _print_spec_gate(orchestrator.work_dir, hard=False):
                    if orchestrator.run_store is not None:
                        orchestrator.run_store.mark_analyzed()
                        print(f"\n[run] {orchestrator.run_store.run_id} 已标记 analyzed，随后 generate 会沿用此目录")
                else:
                    print("\n[run] Spec 未完成，未标记 analyzed。请再执行 analyze。")
                print(f"\n\n[Done] {result}")

            elif command == "generate":
                ensure_preflight(
                    orchestrator.work_dir, api_key, require_deveco=True, require_emulator=False
                )
                if reuse:
                    store = _resume_store(orchestrator)
                    if store is None:
                        print("[续跑] 没有未完成的 run，改为新 run。")
                        reuse = False
                if not reuse:
                    latest = RunStore.latest(orchestrator.work_dir)
                    if latest is not None and latest.awaiting_generate():
                        print(f"\n[run] 继续 {latest.run_id}（不新建 _runs）")
                        _attach_store(orchestrator, latest)
                        latest.continue_command("generate")
                    else:
                        start_run(orchestrator, "generate")
                    if not _print_spec_gate(orchestrator.work_dir, hard=True):
                        continue
                    print("\n--- Creating empty HarmonyOS project (devecocli create) ---")
                    orchestrator.always_create_harmony()
                else:
                    harmony = Path(orchestrator.work_dir) / f"{orchestrator.project_name}_Harmony"
                    if not harmony.exists():
                        print("\n[续跑] 鸿蒙工程不存在，执行 devecocli create")
                        orchestrator.always_create_harmony()
                print("\n[Code Generation Agent - Version Loop]")
                result = orchestrator.run_version_loop(**stream, resume=reuse)
                print(f"\n\n[Done] {result}")

            else:
                print(f"Unknown command: {command}")
                print("Type convert / analyze / generate / quit.")
        except Exception as e:
            print(f"\n[Error] {e}")


def main():
    parser = argparse.ArgumentParser(description="Android-to-HarmonyOS Multi-Agent Conversion System")
    parser.add_argument(
        "--api-key",
        default=None,
        help="API key (default: A2H_API_KEY, then .env, then OPENAI_API_KEY)",
    )
    parser.add_argument("--model", default="qwen3.6-plus", help="Model name")
    parser.add_argument("--base-url", default=None, help="Override the default base URL")
    parser.add_argument(
        "--work-dir",
        default="examples/Landing",
        help="Working directory containing the Android project subfolder",
    )
    parser.add_argument("--no-thinking", dest="enable_thinking", action="store_false", help="Disable model thinking")
    parser.set_defaults(enable_thinking=True)
    parser.add_argument(
        "--reasoning-effort",
        default="xhigh",
        choices=["none", "minimal", "low", "medium", "high", "xhigh", "max"],
        help="Reasoning effort (default xhigh; max is an alias of xhigh)",
    )
    parser.add_argument(
        "--api-timeout",
        type=float,
        default=None,
        help="Stream idle timeout in seconds (default 3600; 0 means no read timeout)",
    )
    parser.add_argument(
        "--reuse",
        action="store_true",
        default=False,
        help="Resume the latest unfinished run (does not recreate the HarmonyOS project)",
    )
    args = parser.parse_args()

    config = ModelConfig(
        api_key=args.api_key or "",
        model=args.model,
        extra_headers={},
        enable_thinking=args.enable_thinking,
        reasoning_effort=args.reasoning_effort,
    )
    if args.base_url:
        config.base_url = args.base_url
    if args.api_timeout is not None:
        config.request_timeout = args.api_timeout

    os.environ["A2H_API_KEY"] = config.resolved_api_key()
    os.environ["A2H_BASE_URL"] = config.base_url
    os.environ["A2H_MODEL"] = config.model
    os.environ["A2H_REASONING_EFFORT"] = config.reasoning_effort

    orchestrator = Orchestrator(model_config=config, work_dir=args.work_dir)
    run_interactive(orchestrator, reuse=args.reuse)


if __name__ == "__main__":
    main()
