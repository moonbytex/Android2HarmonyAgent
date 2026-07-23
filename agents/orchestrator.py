from agents.code_comprehension import CodeComprehensionAgent
from agents.code_generation import CodeGenerationAgent
from agents.code_test import CodeTestAgent
from agents.code_test_executor import CodeTestExecutorAgent
from config.model_config import ModelConfig, create_client
from core.conversation import Conversation, ConversationManager
import json
import re
from pathlib import Path


def _format_tool_args(args: dict) -> str:
    """Pretty format tool call arguments for display."""
    formatted = {}
    for k, v in args.items():
        if isinstance(v, str) and len(v) > 120:
            formatted[k] = v[:120] + "..."
        else:
            formatted[k] = v
    return json.dumps(formatted, ensure_ascii=False, indent=2)


class Orchestrator:
    """Manages agent lifecycle and inter-agent communication.

    The CodeGenerationAgent is the main agent. It can dispatch tasks to
    sub-agents via the `send_message` tool, which is injected at runtime.
    Sub-agents execute synchronously and return results to the caller.
    """

    def __init__(self, model_config: ModelConfig, work_dir: str = "."):
        self.model_config = model_config
        self.client = create_client(model_config)
        self.work_dir = work_dir
        self.conv_manager = ConversationManager()

        # Create independent conversations for each agent
        self.comprehension_agent = CodeComprehensionAgent(
            client=self.client,
            model_config=model_config,
            conversation=self.conv_manager.create_conversation("comprehension"),
            work_dir=work_dir,
        )
        self.generation_agent = CodeGenerationAgent(
            client=self.client,
            model_config=model_config,
            conversation=self.conv_manager.create_conversation("generation"),
            work_dir=work_dir,
        )
        self.test_agent = CodeTestAgent(
            client=self.client,
            model_config=model_config,
            conversation=self.conv_manager.create_conversation("test"),
            work_dir=work_dir,
        )

        self._agents = {
            "code_comprehension": self.comprehension_agent,
            "code_generation": self.generation_agent,
            "code_test": self.test_agent,
        }

        # Wire up dispatch functions so agents can send messages to each other
        self._wire_dispatch()

    def _wire_dispatch(self):
        """Register dispatch functions so agents can send messages to each other."""

        # Callbacks for streaming display (same as main.py)
        _reasoning_started = [False]

        def _on_reasoning(chunk: str):
            if not _reasoning_started[0]:
                print("\n[Thinking]\n", end="", flush=True)
                _reasoning_started[0] = True
            print(chunk, end="", flush=True)

        def _on_text(chunk: str):
            if _reasoning_started[0]:
                print("\n[Response]\n", end="", flush=True)
                _reasoning_started[0] = False
            print(chunk, end="", flush=True)

        def _on_tool(tool_name: str, args: dict):
            print(f"\n\n[Tool Call] {tool_name} {_format_tool_args(args)}\n", end="", flush=True)

        def _dispatch(agent_name: str, prompt: str) -> str:
            agent = self._agents.get(agent_name)
            if agent is None:
                return f"Error: Unknown agent '{agent_name}'. Available: {list(self._agents.keys())}"
            print(f"\n  [Dispatching to {agent_name}]")
            _reasoning_started[0] = False  # Reset state for new dispatch
            result = agent.run(prompt, on_text=_on_text, on_reasoning=_on_reasoning, on_tool=_on_tool)
            print(f"\n  [{agent_name} responded]\n")
            return result

        # Code generation agent can dispatch to comprehension and test agents
        self.generation_agent.register_dispatch_fn(
            _dispatch, available_agents=["code_comprehension", "code_test"]
        )
        # Code test agent can dispatch to comprehension agent only
        self.test_agent.register_dispatch_fn(
            _dispatch, available_agents=["code_comprehension"]
        )

        # Register interceptor on generation agent to clear test agent context
        # when a version-complete signal is sent
        def _on_send_message(agent_name: str, prompt: str) -> bool:
            if agent_name == "code_test":
                match = re.match(r'^(V[\d.]+)\s*版本开发完毕', prompt.strip())
                if match:
                    version = match.group(1)
                    test_agent = self._agents["code_test"]

                    # 1. Rename current conversation log to version-specific file
                    old_path = test_agent._conv_log_path
                    new_path = Path(self.work_dir) / f"code_test_conversation_{version}.jsonl"
                    try:
                        if old_path.exists():
                            old_path.rename(new_path)
                            print(f"\n  [Renamed {old_path.name} to {new_path.name}]")
                    except Exception as e:
                        print(f"\n  [Warning] Failed to rename conversation file: {e}")

                    # 2. Reset _conv_log_path to default for next version
                    test_agent._conv_log_path = Path(self.work_dir) / "code_test_conversation.jsonl"

                    # 3. Clear in-memory conversation history
                    test_agent.conversation.messages.clear()

                    # 4. Reset system_logged so it gets re-logged on next run
                    test_agent._system_logged = False

                    print(f"\n  [Cleared code_test conversation for {version}]")
                    return True
            return False

        self.generation_agent.register_send_message_interceptor(_on_send_message)

        # Register execute_test_case tool on test agent (planner)
        # This tool spawns a fresh executor sub-agent for each test case
        def _execute_test_case(args: dict) -> str:
            """Create a fresh executor agent to run a single test case."""
            test_case_number = args.get("test_case_number")
            version = args.get("version")
            project_name = args.get("project_name")

            if not all([test_case_number, version, project_name]):
                return "Error: execute_test_case requires test_case_number, version, and project_name"

            print(f"\n  [Spawning executor for TC-{test_case_number} of {version}]")
            _reasoning_started[0] = False

            # Create a fresh conversation for this executor
            executor_conversation = Conversation()

            # Create executor agent
            executor = CodeTestExecutorAgent(
                client=self.client,
                model_config=self.model_config,
                conversation=executor_conversation,
                work_dir=self.work_dir,
            )

            # Build prompt for executor
            prompt = f"""请执行第 {test_case_number} 个测试用例。

关键信息：
- 项目名称：{project_name}
- 鸿蒙项目路径：{project_name}_Harmony/
- 测试版本：{version}
- 测试用例文档：TestSpec/{version}.md
- 测试报告文档：TestReport/{version}.md（如果存在，说明之前的测试结果）
- 当前要执行的测试用例编号：TC-{test_case_number}

应用信息：
- bundleName：{project_name}_Harmony/AppScope/app.json5 中的 bundleName 字段
- HAP 包位置：{project_name}_Harmony/entry/build/default/outputs/default/ 目录下的 .hap 文件

请按照工作流程执行：
1. 读取 TestSpec/{version}.md 了解所有测试用例
2. 如果 TestReport/{version}.md 存在，读取了解之前的测试结果
3. 只执行第 {test_case_number} 个测试用例
4. 返回执行摘要（文本格式，不要写文件）

重要提醒：
- `find_component` 返回的坐标是绝对准确的，无需质疑
- 模拟器反应速度非常快，操作后页面状态立即生效，不存在"正在加载中"的情况
- 遇到任何错误（页面显示异常、操作无响应、崩溃等）立即标记 FAIL 并返回结果，**禁止反复尝试或多次截图确认**
- 如果操作后页面没有任何变化，只能说明 APP 存在 BUG，立即标记 FAIL并结束测试，**禁止继续测试"""

            # Run executor and get result
            result = executor.run(
                prompt=prompt,
                on_text=_on_text,
                on_reasoning=_on_reasoning,
                on_tool=_on_tool,
            )

            print(f"\n  [Executor for TC-{test_case_number} completed]")
            return result

        # Define the tool schema
        execute_test_case_tool_def = {
            "type": "function",
            "function": {
                "name": "execute_test_case",
                "description": "启动一个独立的子智能体来执行单个测试用例。子智能体会读取测试文档、执行测试、返回文本摘要。每个子智能体只执行一个测试用例，执行完毕后其上下文（包含截图）会被丢弃。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "test_case_number": {
                            "type": "integer",
                            "description": "测试用例编号（如 1, 2, 3）",
                        },
                        "version": {
                            "type": "string",
                            "description": "版本名（如 V1.0, V2.0）",
                        },
                        "project_name": {
                            "type": "string",
                            "description": "项目名称（如 Landing）",
                        },
                    },
                    "required": ["test_case_number", "version", "project_name"],
                },
            },
        }

        # Register the tool on the test agent (planner)
        self.test_agent.register_custom_tool(
            "execute_test_case",
            execute_test_case_tool_def,
            _execute_test_case,
        )

    def dispatch_to(self, agent_name: str, prompt: str, on_text=None, on_reasoning=None, on_tool=None) -> str:
        """Entry point for user commands to dispatch to an agent."""
        agent = self._agents.get(agent_name)
        if agent is None:
            return f"Error: Unknown agent '{agent_name}'. Available: {list(self._agents.keys())}"
        return agent.run(prompt, on_text=on_text, on_reasoning=on_reasoning, on_tool=on_tool)

    def get_agent(self, agent_name: str):
        """Get direct reference to an agent."""
        return self._agents.get(agent_name)
