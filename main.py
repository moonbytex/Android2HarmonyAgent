"""
Multi-Agent Android-to-HarmonyOS Conversion System
===================================================
An interactive multi-agent system where:
  - Code Comprehension Agent analyzes Android projects and generates markdown docs
  - Code Generation Agent (main) creates specs and generates HarmonyOS project code
  - Code Test Agent verifies the generated project

Usage:
  python main.py [--api-key KEY] [--model MODEL] [--work-dir DIR]
"""

import argparse
import json
from pathlib import Path

from agents.orchestrator import Orchestrator
from config.model_config import ModelConfig


def detect_android_project(work_dir: str) -> str:
    """Auto-detect Android project path from work_dir.

    Convention: if work_dir is examples/Landing,
    then Android project is examples/Landing/Landing_Android.
    """
    p = Path(work_dir)
    candidates = sorted(
        d for d in p.iterdir() if d.is_dir() and d.name.lower().endswith("_android")
    )
    if candidates:
        return str(candidates[0])
    return work_dir


def get_project_name(work_dir: str) -> str:
    """Extract project name from Android project path, e.g. 'Landing_Android' -> 'Landing'."""
    p = Path(detect_android_project(work_dir))
    name = p.name
    if name.lower().endswith("_android"):
        return name[: -len("_android")]
    return name


def create_banner():
    return (
        "=============================================================\n"
        "  Android-to-HarmonyOS Multi-Agent Conversion System\n"
        "=============================================================\n"
        "Commands:\n"
        "  convert            - Full workflow: analyze -> generate (with test iteration)\n"
        "  analyze            - Run code comprehension agent only\n"
        "  generate           - Run code generation agent only\n"
        "  reset              - Reset all agent conversations\n"
        "  chat <message>     - Free-form message to main agent\n"
        "  quit / exit        - Exit the program\n"
        "============================================================="
    )


def _format_tool_args(args: dict) -> str:
    """Pretty format tool call arguments for display."""
    formatted = {}
    for k, v in args.items():
        if isinstance(v, str) and len(v) > 120:
            formatted[k] = v[:120] + "..."
        else:
            formatted[k] = v
    return json.dumps(formatted, ensure_ascii=False, indent=2)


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

        if user_input.lower() == "reset":
            orchestrator = Orchestrator(model_config=orchestrator.model_config, work_dir=orchestrator.work_dir)
            print("All agent conversations have been reset.")
            continue

        command = user_input.lower().split()[0]

        # Callbacks for streaming display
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
            print(f"\n\n[Tool Call] {tool_name} {_format_tool_args(args)}\n", end="", flush=True)

        def _can_reuse_funcspec(work_dir: str) -> bool:
            """Check if FuncSpec directory and list.md exist with content to reuse."""
            funcspec = Path(work_dir) / "FuncSpec"
            list_md = Path(work_dir) / "list.md"
            return funcspec.is_dir() and any(funcspec.iterdir()) and list_md.exists() and list_md.stat().st_size > 0

        def _load_conversation_from_jsonl(agent, jsonl_path: Path) -> bool:
            """Restore agent's conversation history from a JSONL file."""
            if not jsonl_path.exists():
                return False
            conv = agent.conversation
            try:
                seen_system = False
                with open(jsonl_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        entry = json.loads(line)
                        role = entry.get("role")
                        content = entry.get("content")
                        if role == "system":
                            if not seen_system:
                                # Only set system_prompt from the first system entry;
                                # if it was already set by the agent constructor, keep it.
                                if not conv.system_prompt:
                                    conv.system_prompt = content or ""
                                seen_system = True
                            # Don't add system messages to conv.messages —
                            # they're handled by to_api_messages() via system_prompt
                        elif role == "user":
                            conv.add_message("user", content or "")
                        elif role == "assistant":
                            tool_calls = entry.get("tool_calls")
                            reasoning_content = entry.get("reasoning_content")
                            msg = {
                                "role": "assistant",
                                "content": content,
                                "tool_calls": tool_calls,
                            }
                            if reasoning_content:
                                msg["reasoning_content"] = reasoning_content
                            conv.messages.append(msg)
                        elif role == "tool":
                            tool_call_id = entry.get("tool_call_id", "")
                            conv.add_tool_result(tool_call_id, content or "")
                # Mark system prompt as already logged to prevent duplicate entries
                # when the agent is later called via dispatch
                if seen_system:
                    agent._system_logged = True
                print(f"[Loaded conversation from {jsonl_path}]")
                return True
            except Exception as e:
                print(f"[Warning] Failed to load conversation from {jsonl_path}: {e}")
                return False


        if command == "convert":
            android_path = detect_android_project(orchestrator.work_dir)
            project_name = get_project_name(orchestrator.work_dir)
            print(f"\nDetected Android project: {android_path}")
            print(f"Project name: {project_name}")

            # Phase 1: Comprehension agent generates docs first
            if reuse:
                print("\n--- Phase 1: Code Comprehension (reused) ---")
                # Restore conversations from saved JSONL files
                comp_agent = orchestrator.get_agent("code_comprehension")
                _load_conversation_from_jsonl(comp_agent, Path(orchestrator.work_dir) / "code_comprehension_conversation.jsonl")
                gen_agent = orchestrator.get_agent("code_generation")
                loaded = _load_conversation_from_jsonl(gen_agent, Path(orchestrator.work_dir) / "code_generation_conversation.jsonl")
                test_agent = orchestrator.get_agent("code_test")
                _load_conversation_from_jsonl(test_agent, Path(orchestrator.work_dir) / "code_test_conversation.jsonl")
                print("[Comprehension done]")
            else:
                print("\n--- Phase 1: Code Comprehension ---")
                prompt = f"""请分析位于当前目录下 '{project_name}_Android/' 的安卓项目，开始执行你的工作流程。

关键信息：
- 项目名称：{project_name}
- 安卓项目路径：{project_name}_Android/
- 所有输出文件保存到当前目录下（list.md、FuncSpec/、DevSpec.md）

请严格按以下三个阶段执行：
1. 项目探索：探索项目结构，生成 list.md 文件分类清单
2. 分批阅读：按优先级分批阅读所有语义逻辑类文件，全部读完后检查 list.md 是否还有"（未阅读）"标记，有则继续阅读直到全部读完
3. 文档生成：
   - 生成 FuncSpec/ 功能文档目录（overview.md、pages/、navigation.md、api.md、resource_migration.md）
   - 生成 DevSpec.md 版本规划
   - pages/ 中每个页面文档必须包含 ASCII 示意图展示页面布局

不要跳过任何阶段。"""
                print(f"\n[Prompt to code_comprehension]\n{prompt}")
                result = orchestrator.dispatch_to(
                    "code_comprehension", prompt,
                    on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool,
                )
                print(f"\n\n[Comprehension done]")

            # Phase 2: Generation agent takes over
            print("\n--- Phase 2: Code Generation ---")
            gen_agent = orchestrator.get_agent("code_generation")
            _reasoning_started[0] = False
            if reuse and loaded:
                print("[Resuming code generation from saved conversation]")
                result = gen_agent.continue_run(
                    on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool,
                )
            else:
                prompt = f"""请开始将安卓项目 '{project_name}_Android' 转换为鸿蒙项目 '{project_name}_Harmony'。

关键信息：
- 项目名称：{project_name}
- 安卓项目路径：{project_name}_Android/（仅供参考，通过文档了解即可）
- 鸿蒙项目路径：{project_name}_Harmony/（已初始化，直接在其中编写代码）
- 已有文档：list.md、FuncSpec/、DevSpec.md（均在当前目录下）

请按照以下步骤执行：
1. 阅读理解已有的项目文档（list.md、FuncSpec/、DevSpec.md）
2. 逐阶段开发（前置准备 → V1.0 → V2.0...）：
   - 制定当前阶段的计划，写入 PlanSpec.md
   - 发送计划给 code_comprehension 审核，根据建议修改
   - 逐步实现，每完成一步立即记录到 ProgSpec.md
   - 前置准备完成后直接进入下一阶段（不需要检查编译和测试）
   - 每个版本完成后：执行代码检查和编译检查，通过后调度 code_test 进行测试
3. 测试通过后进入下一版本，直到所有版本完成"""
                result = orchestrator.dispatch_to(
                    "code_generation", prompt,
                    on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool,
                )
            print(f"\n\n[Generation complete]")

        elif command == "analyze":
            project_name = get_project_name(orchestrator.work_dir)
            android_path = detect_android_project(orchestrator.work_dir)
            print(f"\nDetected Android project: {android_path}")
            # 工作目录为'{orchestrator.work_dir}'，调用文件相关工具时，所有路径参数默认视为相对于工作目录的相对路径。
            prompt = f"""请分析位于当前目录下 '{project_name}_Android/' 的安卓项目，开始执行你的工作流程。

关键信息：
- 项目名称：{project_name}
- 安卓项目路径：{project_name}_Android/
- 所有输出文件保存到当前目录下（list.md、FuncSpec/、DevSpec.md）

请严格按以下三个阶段执行：
1. 项目探索：探索项目结构，生成 list.md 文件分类清单
2. 分批阅读：按优先级分批阅读所有语义逻辑类文件，全部读完后检查 list.md 是否还有"（未阅读）"标记，有则继续阅读直到全部读完
3. 文档生成：
   - 生成 FuncSpec/ 功能文档目录（overview.md、pages/、navigation.md、api.md、resource_migration.md）
   - 生成 DevSpec.md 版本规划
   - pages/ 中每个页面文档必须包含 ASCII 示意图展示页面布局

不要跳过任何阶段。"""
            print(prompt)
            print("\n[Code Comprehension Agent]")
            _reasoning_started[0] = False
            result = orchestrator.dispatch_to(
                "code_comprehension", prompt,
                on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool,
            )
            print(f"\n\n[Done] {result}")

        elif command == "generate":
            project_name = get_project_name(orchestrator.work_dir)
            prompt = f"""请开始将安卓项目 '{project_name}_Android' 转换为鸿蒙项目 '{project_name}_Harmony'。

关键信息：
- 项目名称：{project_name}
- 安卓项目路径：{project_name}_Android/（仅供参考，通过文档了解即可）
- 鸿蒙项目路径：{project_name}_Harmony/（已初始化，直接在其中编写代码）
- 已有文档：list.md、FuncSpec/、DevSpec.md（均在当前目录下）

请按照以下步骤执行：
1. 阅读理解已有的项目文档（list.md、FuncSpec/、DevSpec.md）
2. 逐阶段开发（前置准备 → V1.0 → V2.0...）：
   - 制定当前阶段的计划，写入 PlanSpec.md
   - 发送计划给 code_comprehension 审核，根据建议修改
   - 逐步实现，每完成一步立即记录到 ProgSpec.md
   - 前置准备完成后直接进入下一阶段（不需要检查编译和测试）
   - 每个版本完成后：执行代码检查和编译检查，通过后调度 code_test 进行测试
3. 测试通过后进入下一版本，直到所有版本完成"""
            print("\n[Code Generation Agent]")
            _reasoning_started[0] = False
            result = orchestrator.dispatch_to(
                "code_generation", prompt,
                on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool,
            )
            print(f"\n\n[Done] {result}")

        elif command == "chat":
            rest = user_input[len("chat"):].strip()
            if not rest:
                print("Usage: chat <message>")
                continue
            print("\n[Code Generation Agent]")
            _reasoning_started[0] = False
            result = orchestrator.dispatch_to(
                "code_generation", rest,
                on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool,
            )
            print(f"\n\n[Done] {result}")

        else:
            print(f"Unknown command: {command}")
            print("Type 'help' or see the banner for available commands.")


def main():
    parser = argparse.ArgumentParser(description="Android-to-HarmonyOS Multi-Agent Conversion System")
    parser.add_argument("--api-key", default="sk-K7Xmfnel10irvuZjfwbINmbwumV4aV7t0ReAx0mRLkk73mHr", help="API key for the model provider")
    parser.add_argument("--model", default="qwen3.6-plus", help="Model name to use")
    # parser.add_argument("--model", default="DeepSeek-V4-Pro", help="Model name to use")
    parser.add_argument("--base-url", default=None, help="Override the default base URL")
    parser.add_argument("--work-dir", default="examples/Landing", help="Working directory containing the Android project subfolder")
    parser.add_argument("--temperature", type=float, default=0.7, help="Model temperature")
    parser.add_argument("--enable-thinking", action="store_true", default=False, help="Enable model thinking/reasoning (disabled by default)")
    parser.add_argument("--reuse", action="store_true", default=False, help="Reuse existing FuncSpec/ docs and conversation instead of re-running comprehension")
    args = parser.parse_args()

    config = ModelConfig(
        api_key=args.api_key,
        model=args.model,
        temperature=args.temperature,
        extra_headers={},
        enable_thinking=args.enable_thinking,
    )
    if args.base_url:
        config.base_url = args.base_url

    orchestrator = Orchestrator(model_config=config, work_dir=args.work_dir)
    run_interactive(orchestrator, reuse=args.reuse)


if __name__ == "__main__":
    main()
