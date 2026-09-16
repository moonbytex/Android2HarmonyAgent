"""Structured DevEco CLI tool for project lifecycle (create/build/lint/run/device)."""

import os
from pathlib import Path

from core.tools.bash import format_bash_result, run_git_bash

DEVECO_ACTIONS = (
    "build",
    "check_lint",
    "run",
    "device_list",
    "emulator_list",
    "emulator_start",
)


def _harmony_dir(work_dir: str, project_name: str) -> Path:
    if project_name:
        return Path(work_dir).resolve() / f"{project_name}_Harmony"
    work = Path(work_dir).resolve()
    cands = sorted(d for d in work.iterdir() if d.is_dir() and d.name.lower().endswith("_harmony"))
    return cands[0] if cands else work / "Harmony"


def _device_args() -> list[str]:
    device = os.environ.get("A2H_DEVICE", "").strip()
    return ["--device", device] if device else []


def run_devecocli(args: list[str], cwd: Path, timeout: int = 300, max_bytes: int = 65536) -> dict:
    quoted = " ".join(_quote(a) for a in args)
    return run_git_bash(f"devecocli {quoted}", cwd=cwd, timeout=timeout, max_bytes=max_bytes)


def _quote(arg: str) -> str:
    if not arg:
        return '""'
    if any(ch in arg for ch in ' \t"\'$&|;<>()\\:'):
        return '"' + arg.replace('"', '\\"') + '"'
    return arg


def tool_deveco(
    action: str = "",
    project_path: str = "",
    skip_build: bool = False,
    emulator_name: str = "",
    work_dir: str = ".",
    project_name: str = "",
    timeout: int = 0,
) -> str:
    action = (action or "").strip()
    if action not in DEVECO_ACTIONS:
        return (
            "Error: invalid action. Use one of: "
            + ", ".join(DEVECO_ACTIONS)
        )

    work = Path(work_dir).resolve()
    harmony = Path(project_path).resolve() if project_path else _harmony_dir(work_dir, project_name)

    if action == "build":
        if not harmony.exists():
            return f"Error: HarmonyOS project not found: {harmony}"
        result = run_devecocli(["build"], cwd=harmony, timeout=timeout or 600)
        return format_bash_result(result)

    if action == "check_lint":
        if not harmony.exists():
            return f"Error: HarmonyOS project not found: {harmony}"
        result = run_devecocli(["check", "lint"], cwd=harmony, timeout=timeout or 180)
        return format_bash_result(result)

    if action == "run":
        if not harmony.exists():
            return f"Error: HarmonyOS project not found: {harmony}"
        args = ["run", "--uninstall"] + _device_args()
        if skip_build:
            args.append("--skip-build")
        result = run_devecocli(args, cwd=harmony, timeout=timeout or 600)
        return format_bash_result(result)

    if action == "device_list":
        result = run_devecocli(["device", "list"], cwd=work, timeout=timeout or 30)
        return format_bash_result(result)

    if action == "emulator_list":
        result = run_devecocli(["emulator", "list"], cwd=work, timeout=timeout or 30)
        return format_bash_result(result)

    if action == "emulator_start":
        if not emulator_name:
            return "Error: emulator_start requires emulator_name."
        result = run_devecocli(
            ["emulator", "start", emulator_name], cwd=work, timeout=timeout or 180
        )
        return format_bash_result(result)

    return f"Error: unhandled action {action}"


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "deveco",
            "description": (
                "Purpose: HarmonyOS project lifecycle via DevEco CLI "
                "(build, lint, install/launch, list/start emulator). "
                "When to use: after writing HarmonyOS code, run check_lint then build; "
                "the test planner uses run to uninstall+install+launch. "
                "Caveats: cwd is the HarmonyOS project for build/lint/run. "
                "Do not use bash/hdc/hvigorw/codelinter for these tasks. "
                "create is performed by the runtime, not this tool. "
                "Set A2H_DEVICE if multiple devices are connected."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": list(DEVECO_ACTIONS),
                        "description": (
                            "build: compile the HarmonyOS project. "
                            "check_lint: DevEco code linter. "
                            "run: build (unless skip_build) + uninstall + install + launch. "
                            "device_list / emulator_list / emulator_start: device management."
                        ),
                    },
                    "project_path": {
                        "type": "string",
                        "description": "HarmonyOS project directory. Defaults to {project}_Harmony under work_dir.",
                    },
                    "skip_build": {
                        "type": "boolean",
                        "description": "For action=run, deploy existing artifacts without rebuilding.",
                    },
                    "emulator_name": {
                        "type": "string",
                        "description": "Required for emulator_start.",
                    },
                },
                "required": ["action"],
            },
        },
    }
]
