from agents.base_agent import BaseAgent
from core.prompt_loader import load_prompt


class CodeGenerationAgent(BaseAgent):
    name = "code_generation"

    def __init__(
        self,
        client,
        model_config,
        conversation,
        work_dir: str = ".",
        project_name: str = "",
        version: str = "",
        run_store=None,
        profile=None,
        case: str = "",
    ):
        conversation.system_prompt = load_prompt(
            "code_generation",
            project_name=project_name,
            work_dir=work_dir,
            version=version,
        )
        super().__init__(
            client,
            model_config,
            conversation,
            work_dir,
            project_name=project_name,
            version=version,
            run_store=run_store,
            profile=profile,
            case=case,
        )
