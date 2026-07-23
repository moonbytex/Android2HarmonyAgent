from agents.base_agent import BaseAgent
from config.agent_config import CODE_TEST_PROMPT


class CodeTestAgent(BaseAgent):
    """Sub-agent that tests the generated HarmonyOS project against specifications.

    Currently a stub - implementation to be added later.
    """

    name = "code_test"

    def __init__(self, client, model_config, conversation, work_dir: str = "."):
        conversation.system_prompt = CODE_TEST_PROMPT
        allowed_tools = ["read", "write", "glob", "grep", "edit", "bash", "read_image"]
        super().__init__(client, model_config, conversation, work_dir, allowed_tools=allowed_tools)
