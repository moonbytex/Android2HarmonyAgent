from agents.base_agent import BaseAgent
from core.prompt_loader import load_prompt


class CodeComprehensionAgent(BaseAgent):
    name = "code_comprehension"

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
            "code_comprehension", project_name=project_name, work_dir=work_dir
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
