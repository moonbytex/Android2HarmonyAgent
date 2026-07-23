"""
Test: verify bash tool uses PowerShell and can run codelinter/hvigorw.
Test: verify grep tool can search in both files and directories.
Test: verify find_component tool can search UI components in HarmonyOS simulator.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.tools import execute_tool

work_dir = str(Path(__file__).resolve().parent)

# ── Create tmp.md for grep testing ──
# tmp_content = """# Test File
#
# This is a test file for grep tool.
#
# ## Section 1: Hello World
# Hello, this is a test line.
# Another line with keyword: search_target.
#
# ## Section 2: More Content
# This line contains search_target again.
# No match here.
# Final line with search_target at the end.
# """
# tmp_path = Path(work_dir) / "tmp.md"
# tmp_path.write_text(tmp_content, encoding="utf-8")
# print(f"Created tmp.md at {tmp_path}")
# print()

tests = [
    # ── bash tests ──
    # ("echo hello", ("bash", {"command": "echo hello"})),
    # ("dir first item", ("bash", {"command": "Get-ChildItem | Select-Object -First 1"})),
    # ("pwd", ("bash", {"command": "pwd"})),
    # ("codelinter", ("bash", {"command": r"codelinter C:\Users\HITSZ\Desktop\Android2HarmonyAgent\examples\Landing\Landing_Harmony"})),
    # ("hvigorw", ("bash", {"command": r"cd C:\Users\HITSZ\Desktop\Android2HarmonyAgent\examples\Landing\Landing_Harmony; hvigorw assembleHap"})),
    # ("hvigorw", ("bash", {"command": "cd C:\\Users\\HITSZ\\Desktop\\Android2HarmonyAgent\\examples\\Landing\\Landing_Harmony; hvigorw assembleHap"})),
    # ("hdc", ("bash", {"command": "hdc list targets"})),

    # ── grep tests ──
    # # grep: search in a single file (content mode)
    # ("grep file content", ("grep", {"pattern": "search_target", "path": "tmp.md", "output_mode": "content"})),
    # # grep: search in a single file (count mode)
    # ("grep file count", ("grep", {"pattern": "search_target", "path": "tmp.md", "output_mode": "count"})),
    # # grep: search in a single file (files_with_matches mode)
    # ("grep file matches", ("grep", {"pattern": "search_target", "path": "tmp.md", "output_mode": "files_with_matches"})),
    # # grep: search in a directory
    # ("grep dir content", ("grep", {"pattern": "search_target", "path": ".", "glob": "tmp.md", "output_mode": "content"})),
    # # grep: no match
    # ("grep no match", ("grep", {"pattern": "nonexistent_keyword_xyz", "path": "tmp.md", "output_mode": "content"})),

    # ── find_component tests ──
    # find_component: search by text
    # ("find_component by text", ("find_component", {"text": "完成"})),
    # find_component: search by hint
    # ("find_component by hint", ("find_component", {"hint": "如账号/邮箱等"})),
    # find_component: list all interactive components
    # ("find_component list_interactive", ("find_component", {"action": "list_interactive"})),

    # ── glob tests ──
    # glob: search for .hap files in Landing_Harmony
    # ("glob search hap files", ("glob", {"pattern": "**/*.hap", "path": "examples/Landing/Landing_Harmony"})),

    # ── build_check tests ──
    ("build_check full", ("build_check", {"project_path": "examples/Landing/Landing_Harmony"})),
    # ("build_check skip lint", ("build_check", {"project_path": "examples/Landing/Landing_Harmony", "skip_lint": True})),
    # ("build_check skip build", ("build_check", {"project_path": "examples/Landing/Landing_Harmony", "skip_build": True})),
]

for name, (tool_name, args) in tests:
    print(f"{'='*50}")
    print(f"Test: {name}")
    print(f"Tool: {tool_name}, Args: {args}")
    result = execute_tool(tool_name, args, work_dir)
    print(f"Result:\n{result}")
    print()

# ── Cleanup tmp.md ──
# tmp_path.unlink(missing_ok=True)
# print(f"Cleaned up tmp.md")
