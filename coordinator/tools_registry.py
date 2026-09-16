"""Temporary leaf agents: one fresh conversation per task, then discarded."""

from core.conversation import Conversation

_TEMP_FACTORIES: dict = {}


def register_temp_agent(agent_name: str, factory):
    _TEMP_FACTORIES[agent_name] = factory


def is_temp_agent(agent_name: str) -> bool:
    return agent_name in _TEMP_FACTORIES


def temp_agent_names() -> list:
    return list(_TEMP_FACTORIES.keys())


def create_temp_agent(
    agent_name: str,
    client,
    model_config,
    work_dir: str,
    project_name: str = "",
    version: str = "",
    run_store=None,
    case: str = "",
):
    factory = _TEMP_FACTORIES.get(agent_name)
    if factory is None:
        return None
    return factory(
        client=client,
        model_config=model_config,
        conversation=Conversation(),
        work_dir=work_dir,
        project_name=project_name,
        version=version,
        run_store=run_store,
        case=case,
    )


def _register_builtin_temp_agents():
    from agents.code_test_executor import CodeTestExecutorAgent

    register_temp_agent("code_test_executor", CodeTestExecutorAgent)


_register_builtin_temp_agents()
