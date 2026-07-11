from agents.base_agent import BaseAgent
from config.agent_config import CODE_COMPREHENSION_PROMPT


class CodeComprehensionAgent(BaseAgent):
    """Sub-agent that analyzes Android projects and generates markdown documentation."""

    name = "code_comprehension"

    def __init__(self, client, model_config, conversation, work_dir: str = "."):
        conversation.system_prompt = CODE_COMPREHENSION_PROMPT
        super().__init__(client, model_config, conversation, work_dir)
