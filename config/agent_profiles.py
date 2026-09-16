"""Per-agent runtime profiles (model / tools / dispatch targets)."""

from dataclasses import dataclass, field, replace
from typing import Optional

from config.model_config import ModelConfig, normalize_reasoning_effort

DEFAULT_TOOLS = {
    "code_comprehension": ["read", "write", "glob", "grep", "edit", "bash"],
    "code_generation": ["read", "write", "glob", "grep", "edit", "bash", "deveco"],
    "code_test": ["read", "write", "glob", "grep", "edit", "bash", "deveco"],
    "code_test_executor": ["read", "glob", "grep", "deveco_ui"],
    "image_intro": ["read", "write", "glob"],
}

DEFAULT_TARGETS = {
    "code_comprehension": [],
    "code_generation": ["code_test"],
    "code_test": ["code_test_executor"],
    "code_test_executor": [],
    "image_intro": [],
}


@dataclass
class AgentProfile:
    name: str
    model: Optional[str] = None
    max_tokens: Optional[int] = None
    enable_thinking: Optional[bool] = None
    reasoning_effort: Optional[str] = None
    allowed_tools: list[str] = field(default_factory=list)
    available_agents: list[str] = field(default_factory=list)
    timeout_s: int = 0

    def merge_model(self, base: ModelConfig) -> ModelConfig:
        cfg = replace(base)
        if self.model:
            cfg.model = self.model
        if self.max_tokens is not None:
            cfg.max_tokens = self.max_tokens
        if self.enable_thinking is not None:
            cfg.enable_thinking = self.enable_thinking
        if self.reasoning_effort:
            cfg.reasoning_effort = normalize_reasoning_effort(self.reasoning_effort)
        return cfg


def get_profile(name: str, **overrides) -> AgentProfile:
    profile = AgentProfile(
        name=name,
        allowed_tools=list(DEFAULT_TOOLS.get(name, [])),
        available_agents=list(DEFAULT_TARGETS.get(name, [])),
    )
    for key, value in overrides.items():
        if value is not None and hasattr(profile, key):
            setattr(profile, key, value)
    return profile
