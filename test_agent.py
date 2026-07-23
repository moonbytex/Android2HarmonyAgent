"""
Test: verify execute_test_case tool can spawn executor agent.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.conversation import Conversation
from config.model_config import ModelConfig, create_client
from agents.code_test_executor import CodeTestExecutorAgent

work_dir = str(Path(__file__).resolve().parent)


def test_execute_test_case():
    """Test the execute_test_case tool by spawning an executor agent."""
    print("=" * 50)
    print("Test: execute_test_case - spawn executor agent")
    print("=" * 50)

    # Create model config
    model_config = ModelConfig(
        api_key="sk-K7Xmfnel10irvuZjfwbINmbwumV4aV7t0ReAx0mRLkk73mHr",
        model="qwen3.6-plus"
    )

    # Create client
    client = create_client(model_config)

    # Create a fresh conversation for the executor
    executor_conversation = Conversation()

    # Create executor agent
    executor = CodeTestExecutorAgent(
        client=client,
        model_config=model_config,
        conversation=executor_conversation,
        work_dir=work_dir,
    )

    # Build prompt for executor
    test_case_number = 5
    version = "V1.0"
    project_name = "Landing"

    prompt = f"""请执行第 {test_case_number} 个测试用例。

关键信息：
- 项目名称：{project_name}
- 鸿蒙项目路径：examples/{project_name}/{project_name}_Harmony/
- 测试版本：{version}
- 测试用例文档：examples/{project_name}/TestSpec/{version}.md
- 测试报告文档：examples/{project_name}/TestReport/{version}.md（如果存在，说明之前的测试结果）
- 当前要执行的测试用例编号：TC-{test_case_number}

应用信息：
- bundleName：examples/{project_name}/{project_name}_Harmony/AppScope/app.json5 中的 bundleName 字段
- HAP 包位置：examples/{project_name}/{project_name}_Harmony/entry/build/default/outputs/default/ 目录下的 .hap 文件

请按照工作流程执行：
1. 读取 TestSpec/{version}.md 了解所有测试用例
2. 如果 TestReport/{version}.md 存在，读取了解之前的测试结果
3. 只执行第 {test_case_number} 个测试用例
4. 返回执行摘要（文本格式，不要写文件）

重要提醒：
- `find_component` 返回的坐标是绝对准确的，无需质疑
- 模拟器反应速度非常快，操作后页面状态立即生效，不存在"正在加载中"的情况
- 遇到任何错误（页面显示异常、操作无响应、崩溃等）立即标记 FAIL 并返回结果，**禁止反复尝试或多次截图确认**
- 如果操作后页面没有任何变化，只能说明 APP 存在 BUG，立即标记 FAIL并结束测试，**禁止继续测试**"""

    print(f"\nPrompt:\n{prompt}\n")
    print("-" * 50)

    # Run executor and get result
    result = executor.run(prompt=prompt)

    print("\n" + "=" * 50)
    print("Executor Result:")
    print("=" * 50)
    print(result)
    print()


if __name__ == "__main__":
    test_execute_test_case()
