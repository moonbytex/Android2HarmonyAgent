"""Tool registry: OpenAI function definitions + dispatch."""

from pathlib import Path

from . import bash, deveco, deveco_ui, fs

_HANDLERS = {
    "read": fs.tool_read,
    "write": fs.tool_write,
    "glob": fs.tool_glob,
    "grep": fs.tool_grep,
    "edit": fs.tool_edit,
    "bash": bash.tool_bash,
    "deveco": deveco.tool_deveco,
    "deveco_ui": deveco_ui.tool_deveco_ui,
}


def get_tool_definitions() -> list[dict]:
    return fs.TOOLS + bash.TOOLS + deveco.TOOLS + deveco_ui.TOOLS


def execute_tool(
    tool_name: str,
    args: dict,
    work_dir: str = ".",
    update_list_md: bool = False,
    project_name: str = "",
):
    fn = _HANDLERS.get(tool_name)
    if fn is None:
        return f"Error: Unknown tool '{tool_name}'. Available: {list(_HANDLERS.keys())}"
    sig_keys = set(fn.__code__.co_varnames[: fn.__code__.co_argcount])
    filtered = {k: v for k, v in (args or {}).items() if k in sig_keys}
    filtered["work_dir"] = str(Path(work_dir).resolve())
    if "update_list_md" in sig_keys:
        filtered["update_list_md"] = update_list_md
    if "project_name" in sig_keys:
        filtered["project_name"] = project_name or ""
    try:
        return fn(**filtered)
    except Exception as e:
        return f"Error executing tool: {e}"
