from dataclasses import dataclass, field


@dataclass
class ModelConfig:
    # base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    base_url: str = "https://cwaln.com/v1"
    api_key: str = ""
    model: str = "qwen3.6-plus"
    # model: str = "DeepSeek-V4-Pro"
    temperature: float = 0.7
    max_tokens: int = 32768
    extra_headers: dict = field(default_factory=dict)
    enable_thinking: bool = False


def create_client(config: ModelConfig):
    from openai import OpenAI

    return OpenAI(
        base_url=config.base_url,
        api_key=config.api_key,
        default_headers=config.extra_headers,
    )
