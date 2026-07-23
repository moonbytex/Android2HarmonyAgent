from agents.base_agent import BaseAgent
from config.agent_config import CODE_TEST_EXECUTOR_PROMPT


class CodeTestExecutorAgent(BaseAgent):
    """Sub-agent that executes a single test case.

    Each instance is created fresh for one test case execution,
    accumulates screenshots in its own conversation context,
    returns a text summary, then gets discarded.
    """

    name = "code_test_executor"

    def __init__(self, client, model_config, conversation, work_dir: str = "."):
        conversation.system_prompt = CODE_TEST_EXECUTOR_PROMPT
        allowed_tools = ["read", "glob", "grep", "bash", "read_image", "find_component"]
        super().__init__(client, model_config, conversation, work_dir, allowed_tools=allowed_tools)
