from agents.base_agent import BaseAgent
from config.agent_config import CODE_GENERATION_PROMPT


class CodeGenerationAgent(BaseAgent):
    """Main agent that orchestrates the conversion process.

    Reads comprehension docs, creates DevSpec.md and ImplSpec.md,
    then generates the HarmonyOS project code.
    """

    name = "code_generation"

    def __init__(self, client, model_config, conversation, work_dir: str = "."):
        conversation.system_prompt = CODE_GENERATION_PROMPT
        super().__init__(client, model_config, conversation, work_dir)
