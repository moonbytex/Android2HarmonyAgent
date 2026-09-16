"""智能体系统提示词配置。

提示词模板统一存放在根目录 prompts_*.md 中（用户要求暂不内联到本文件），
由 core/prompt_loader.load_prompt() 动态加载并完成静态占位符替换。

本文件提供 5 个兼容常量，保留旧 import 路径；
其值由本模块在 import 时调用 prompt_loader 加载（project_name/work_dir 为空时按"原样"返回，
调用方在使用前应调用 reload_with() 注入实际值，或在智能体构造时直接调
load_prompt() 覆盖 conversation.system_prompt）。
"""

from core.prompt_loader import load_prompt, reload_prompt

# 模块级注入（默认空，调用方可在 main.py 启动后调 reset_with() 重新加载）
_PROJECT_NAME: str = ""
_WORK_DIR: str = "."


def reset_with(project_name: str = "", work_dir: str = ".") -> None:
    """注入项目名/工作目录后重新加载所有提示词（main.py 启动时调用一次）。"""
    global _PROJECT_NAME, _WORK_DIR
    _PROJECT_NAME = project_name
    _WORK_DIR = work_dir
    # 清理缓存，使下次访问常量时重新加载
    for name in (
        "code_comprehension",
        "code_generation",
        "code_test",
        "code_test_executor",
        "image_intro",
    ):
        reload_prompt(name)


def _p(name: str) -> str:
    return load_prompt(name, project_name=_PROJECT_NAME, work_dir=_WORK_DIR)


# 兼容旧 import 路径的 5 个常量
CODE_COMPREHENSION_PROMPT = _p("code_comprehension")
CODE_GENERATION_PROMPT = _p("code_generation")
CODE_TEST_PROMPT = _p("code_test")
CODE_TEST_EXECUTOR_PROMPT = _p("code_test_executor")
IMAGE_INTRO_PROMPT = _p("image_intro")