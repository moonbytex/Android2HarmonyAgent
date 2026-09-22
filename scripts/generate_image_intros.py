"""固定程序：并行生成安卓截图的文字介绍。

用法（理解智能体通过 bash 运行，也可手动运行）：
    python scripts/generate_image_intros.py --work-dir DIR
                                            [--screenshots-dir DIR] [--output-dir DIR]
                                            [--max-workers N] [--api-key KEY]

由 convert/analyze 流程调用时必须带 `--work-dir`（工作目录绝对路径）。
Key / base-url / 模型默认读环境变量（main.py 启动时注入）或项目根目录 `.env`，
不必再传 `--api-key`，除非要覆盖。

目录约定（规划 §4.3）：
- 安卓截图：{工作目录}/Android_images/（如 Screenshot_1.png）
- 截图介绍：{工作目录}/FuncSpec/page_images/{截图名}_intro.md
- 介绍文件头部标注"对应页面：<页面名>"

流程：
1. 读取模型配置（环境变量 A2H_API_KEY/A2H_BASE_URL/A2H_MODEL/A2H_REASONING_EFFORT，
   由 main.py 启动时注入；也可用命令行参数覆盖）
2. 扫描截图目录，跳过已生成介绍的截图（幂等，支持断点续跑）
3. 每张截图新建一个独立的截图介绍子智能体（每图一个对话，用完即弃）
4. 线程池并行调度：每个子智能体读 overview + 读指定截图 + 判断所属页面 + 落盘介绍
"""

import argparse
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# 保证从任意工作目录运行时都能导入项目根目录的模块
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agents.image_intro import ImageIntroAgent  # noqa: E402
from config.model_config import ModelConfig, create_client, normalize_reasoning_effort  # noqa: E402
from runtime.run_store import RunStore  # noqa: E402

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def natural_sort_key(path: Path):
    """自然序排序：Screenshot_2 排在 Screenshot_10 之前。"""
    parts = re.split(r"(\d+)", path.stem)
    return [int(p) if p.isdigit() else p.lower() for p in parts]


def build_prompt(screenshot_rel: str, output_rel: str) -> str:
    return f"""Write a text intro for one Android screenshot.
- Screenshot: {screenshot_rel}
- Overview: FuncSpec/overview.md
- Output: {output_rel}

1. read FuncSpec/overview.md
2. read the screenshot above
3. Match it to a page in the overview
4. write the intro (page, UI layout, key components) to the output file

Read only this one screenshot. The intro must include visible component text and positions.
"""


def describe_one(client, model_config, work_dir: Path, screenshot: Path,
                 output_dir: Path, log_dir: Path, project_name: str = "",
                 run_store=None) -> tuple:
    """运行一个截图介绍子智能体。返回 (截图名, 是否成功, 结果摘要)。"""
    stem = screenshot.stem
    try:
        screenshot_rel = screenshot.relative_to(work_dir).as_posix()
    except ValueError:
        screenshot_rel = str(screenshot)
    output_file = output_dir / f"{stem}_intro.md"
    output_rel = output_file.relative_to(work_dir).as_posix()

    agent = ImageIntroAgent.create_fresh(
        client=client,
        model_config=model_config,
        work_dir=str(work_dir),
        project_name=project_name or "",
        run_store=run_store,
        case=stem,
    )
    if run_store is None:
        log_dir.mkdir(parents=True, exist_ok=True)
        agent._conv_log_path = log_dir / f"{stem}.jsonl"
        agent._conv_log_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        result = agent.run(build_prompt(screenshot_rel, output_rel))
    except Exception as e:
        return stem, False, f"子智能体运行出错: {e}"

    if output_file.exists() and output_file.stat().st_size > 0:
        first_line = result.strip().splitlines()[0] if result.strip() else "介绍已生成"
        return stem, True, first_line
    return stem, False, f"未生成介绍文件: {output_rel}"


def main():
    parser = argparse.ArgumentParser(description="并行生成安卓截图的文字介绍")
    parser.add_argument("--work-dir", default=".", help="工作目录（默认当前目录）")
    parser.add_argument("--project-name", default=None, help="项目名称（仅用于日志展示）")
    parser.add_argument("--screenshots-dir", default=None, help="截图目录（默认 {work-dir}/Android_images）")
    parser.add_argument("--output-dir", default=None, help="介绍输出目录（默认 {work-dir}/FuncSpec/page_images）")
    parser.add_argument("--max-workers", type=int, default=4, help="并行子智能体数量上限（默认 4）")
    parser.add_argument("--api-key", default=None, help="覆盖 API key（默认读环境变量 A2H_API_KEY）")
    parser.add_argument("--base-url", default=None, help="覆盖 API 地址（默认读环境变量 A2H_BASE_URL）")
    parser.add_argument("--model", default=None, help="覆盖模型名（默认读环境变量 A2H_MODEL）")
    parser.add_argument("--reasoning-effort", default=None, help="覆盖推理力度（默认读环境变量 A2H_REASONING_EFFORT）")
    args = parser.parse_args()

    work_dir = Path(args.work_dir).resolve()
    screenshots_dir = Path(args.screenshots_dir).resolve() if args.screenshots_dir else work_dir / "Android_images"
    output_dir = Path(args.output_dir).resolve() if args.output_dir else work_dir / "FuncSpec" / "page_images"
    log_dir = work_dir / "image_intro_logs"
    run_dir = os.environ.get("A2H_RUN_DIR", "")
    run_store = None
    if run_dir:
        run_store = RunStore.load(Path(run_dir))
        log_dir = Path(run_dir) / "agents" / "image_intro"

    if not screenshots_dir.exists():
        print(f"错误：截图目录不存在: {screenshots_dir}")
        print("请将安卓截图放到工作目录的 Android_images/ 下（如 Screenshot_1.png）")
        sys.exit(1)

    overview = work_dir / "FuncSpec" / "overview.md"
    if not overview.exists():
        print(f"错误：未找到 {overview}。请先生成 overview.md 再运行本程序。")
        sys.exit(1)

    screenshots = sorted(
        (p for p in screenshots_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS),
        key=natural_sort_key,
    )
    if not screenshots:
        print(f"截图目录 {screenshots_dir} 中没有截图，跳过截图介绍生成。")
        sys.exit(0)

    output_dir.mkdir(parents=True, exist_ok=True)

    # 已有介绍文件的截图跳过（幂等，支持断点续跑）
    pending = []
    for p in screenshots:
        intro = output_dir / f"{p.stem}_intro.md"
        if not (intro.exists() and intro.stat().st_size > 0):
            pending.append(p)
    skipped = len(screenshots) - len(pending)
    project_label = f"（项目：{args.project_name}）" if args.project_name else ""
    print(f"共 {len(screenshots)} 张截图{project_label}，已跳过 {skipped} 张已有介绍，待生成 {len(pending)} 张。")
    if not pending:
        print("所有截图介绍已就绪。")
        sys.exit(0)

    api_key = args.api_key or ModelConfig().resolved_api_key()
    if not api_key:
        print("错误：无法获取 API key。请通过 main.py 运行（自动注入环境变量）、设置 A2H_API_KEY，或用 --api-key 指定。")
        sys.exit(1)

    model_config = ModelConfig(api_key=api_key)
    base_url = args.base_url or os.environ.get("A2H_BASE_URL")
    model = args.model or os.environ.get("A2H_MODEL")
    if base_url:
        model_config.base_url = base_url
    if model:
        model_config.model = model
    reasoning_effort = args.reasoning_effort or os.environ.get("A2H_REASONING_EFFORT")
    if reasoning_effort:
        model_config.reasoning_effort = normalize_reasoning_effort(reasoning_effort)
    client = create_client(model_config)

    project_name = args.project_name or os.environ.get("A2H_PROJECT_NAME", "") or ""
    results = []
    with ThreadPoolExecutor(max_workers=max(1, args.max_workers)) as pool:
        futures = {
            pool.submit(
                describe_one, client, model_config, work_dir, shot, output_dir, log_dir, project_name, run_store
            ): shot
            for shot in pending
        }
        for future in as_completed(futures):
            shot = futures[future]
            try:
                stem, ok, summary = future.result()
            except Exception as e:
                stem, ok, summary = shot.stem, False, f"未捕获异常: {e}"
            results.append((stem, ok, summary))
            print(f"[{'OK' if ok else 'FAIL'}] {stem}: {summary[:200]}")

    ok_count = sum(1 for _, ok, _ in results if ok)
    print(f"\n截图介绍生成完成：{ok_count}/{len(results)} 成功。")
    print(f"介绍文件目录：{output_dir}")
    sys.exit(0 if ok_count > 0 else 1)


if __name__ == "__main__":
    main()

