"""Offline tests for filesystem, bash, and tool registry."""

import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.tools import execute_tool, get_tool_definitions
from core.tools.bash import find_git_bash, to_posix
from core.tools.deveco_ui import _hdc_command, tool_deveco_ui
from core.tools.fs import is_android_tree

PNG_1x1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _git_bash_available() -> bool:
    try:
        find_git_bash()
        return True
    except FileNotFoundError:
        return False


class ToolRegistryTests(unittest.TestCase):
    def test_tool_names(self):
        names = [t["function"]["name"] for t in get_tool_definitions()]
        self.assertEqual(
            names,
            ["read", "write", "glob", "grep", "edit", "bash", "deveco", "deveco_ui"],
        )
        self.assertNotIn("build_check", names)
        self.assertNotIn("find_component", names)
        self.assertNotIn("ui_action", names)

    def test_descriptions_are_english(self):
        for t in get_tool_definitions():
            desc = t["function"]["description"]
            self.assertIn("Purpose:", desc)
            self.assertIn("When to use:", desc)
            self.assertIn("Caveats:", desc)

    def test_unknown_tool(self):
        result = execute_tool("build_check", {"project_path": "x"}, work_dir=".")
        self.assertIn("Unknown tool", result)


class FilesystemToolTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.work = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_write_read_edit_grep_glob(self):
        wd = str(self.work)
        written = execute_tool(
            "write",
            {"file_path": "notes/hello.md", "content": "alpha\nsearch_target\nalpha\n"},
            work_dir=wd,
        )
        self.assertIn("Successfully wrote", written)

        text = execute_tool("read", {"file_path": "notes/hello.md"}, work_dir=wd)
        self.assertIn("search_target", text)
        self.assertIn("1\t", text)

        edited = execute_tool(
            "edit",
            {
                "file_path": "notes/hello.md",
                "old_string": "search_target",
                "new_string": "found_it",
            },
            work_dir=wd,
        )
        self.assertIn("Successfully edited", edited)

        grep = execute_tool(
            "grep",
            {"pattern": "found_it", "path": ".", "output_mode": "content"},
            work_dir=wd,
        )
        self.assertIn("found_it", grep)

        globbed = execute_tool("glob", {"pattern": "**/*.md"}, work_dir=wd)
        self.assertIn("hello.md", globbed.replace("\\", "/"))

    def test_grep_count_is_per_file_total(self):
        wd = str(self.work)
        lines = ["keep"] * 49 + ["marker unread here", "other", "unread again"]
        execute_tool(
            "write",
            {"file_path": "list.md", "content": "\n".join(lines) + "\n"},
            work_dir=wd,
        )
        counted = execute_tool(
            "grep",
            {"pattern": "unread", "path": "list.md", "output_mode": "count"},
            work_dir=wd,
        )
        self.assertEqual(counted.strip(), "list.md:2")
        self.assertNotIn("list.md:50", counted)
        empty = execute_tool(
            "grep",
            {"pattern": r"\(unread\)", "path": "list.md", "output_mode": "count"},
            work_dir=wd,
        )
        self.assertIn("No matches", empty)

    def test_grep_files_with_matches_is_labeled(self):
        wd = str(self.work)
        execute_tool(
            "write",
            {"file_path": "list.md", "content": "- a.kt (unread)\n"},
            work_dir=wd,
        )
        named = execute_tool(
            "grep",
            {"pattern": r"\(unread\)", "path": "list.md", "output_mode": "files_with_matches"},
            work_dir=wd,
        )
        self.assertIn("Files with matches", named)
        self.assertIn("list.md", named)
        defaulted = execute_tool(
            "grep",
            {"pattern": r"\(unread\)", "path": "list.md"},
            work_dir=wd,
        )
        self.assertIn("(unread)", defaulted)
        self.assertIn("a.kt", defaulted)

    def test_edit_requires_unique_string(self):
        wd = str(self.work)
        execute_tool("write", {"file_path": "dup.txt", "content": "aa\naa\n"}, work_dir=wd)
        result = execute_tool(
            "edit",
            {"file_path": "dup.txt", "old_string": "aa", "new_string": "bb"},
            work_dir=wd,
        )
        self.assertIn("appears 2 times", result)

    def test_android_tree_write_blocked(self):
        android = self.work / "Demo_Android" / "src"
        android.mkdir(parents=True)
        self.assertTrue(is_android_tree(android / "Main.kt"))
        result = execute_tool(
            "write",
            {"file_path": "Demo_Android/src/Main.kt", "content": "nope"},
            work_dir=str(self.work),
        )
        self.assertIn("refusing to write", result)
        self.assertFalse((android / "Main.kt").exists())

    def test_runs_dir_is_blocked(self):
        secret = self.work / "_runs" / "20260101_000000" / "state.json"
        secret.parent.mkdir(parents=True)
        secret.write_text('{"status": "running"}\n', encoding="utf-8")
        wd = str(self.work)
        read = execute_tool("read", {"file_path": "_runs/20260101_000000/state.json"}, work_dir=wd)
        self.assertIn("refusing to access", read)
        globbed = execute_tool("glob", {"pattern": "**/*", "path": "."}, work_dir=wd)
        self.assertNotIn("state.json", globbed)
        glob_runs = execute_tool("glob", {"pattern": "**/*", "path": "_runs"}, work_dir=wd)
        self.assertIn("refusing to access", glob_runs)
        grepped = execute_tool("grep", {"pattern": "running", "path": "."}, work_dir=wd)
        self.assertNotIn("state.json", grepped)
        grep_runs = execute_tool("grep", {"pattern": "running", "path": "_runs"}, work_dir=wd)
        self.assertIn("refusing to access", grep_runs)
        bash = execute_tool("bash", {"command": "cat _runs/20260101_000000/state.json"}, work_dir=wd)
        self.assertIn("refusing to access", bash)

    def test_list_md_unread_marker(self):
        (self.work / "list.md").write_text(
            "## Semantic files\n\n- app/Main.kt (unread)\n",
            encoding="utf-8",
        )
        (self.work / "app").mkdir()
        (self.work / "app" / "Main.kt").write_text("fun main() {}\n", encoding="utf-8")
        execute_tool(
            "read",
            {"file_path": "app/Main.kt"},
            work_dir=str(self.work),
            update_list_md=True,
        )
        text = (self.work / "list.md").read_text(encoding="utf-8")
        self.assertNotIn("(unread)", text)

    def test_read_image_returns_multimodal_dict(self):
        png = self.work / "icon.png"
        png.write_bytes(PNG_1x1)
        result = execute_tool("read", {"file_path": "icon.png"}, work_dir=str(self.work))
        self.assertIsInstance(result, list)
        images = [item for item in result if isinstance(item, dict) and item.get("type") == "image"]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["mime"], "image/png")
        self.assertTrue(images[0]["data"])

    def test_read_missing_file(self):
        result = execute_tool("read", {"file_path": "nope.txt"}, work_dir=str(self.work))
        self.assertIn("File not found", result)

    def test_empty_bash_command(self):
        result = execute_tool("bash", {"command": "  "}, work_dir=str(self.work))
        self.assertIn("empty command", result)


@unittest.skipUnless(_git_bash_available(), "Git Bash is not installed")
class GitBashToolTests(unittest.TestCase):
    def test_echo(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = execute_tool("bash", {"command": "echo hello_git_bash"}, work_dir=tmp)
            self.assertIn("exit_code: 0", result)
            self.assertIn("hello_git_bash", result)

    def test_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = execute_tool("bash", {"command": "exit 7"}, work_dir=tmp)
            self.assertIn("exit_code: 7", result)

    def test_to_posix_drive(self):
        posix = to_posix(Path(r"C:\Users\demo"))
        self.assertTrue(posix.startswith("/c/"))
        self.assertNotIn("\\", posix)

    def test_deveco_quote_windows_path(self):
        from core.tools.deveco import _quote

        quoted = _quote(r"C:\Users\demo\file.png")
        self.assertTrue(quoted.startswith('"') and quoted.endswith('"'))
        drive = _quote("C:/Users/demo/file.png")
        self.assertEqual(drive, '"C:/Users/demo/file.png"')


class DevEcoUiValidationTests(unittest.TestCase):
    def test_invalid_action(self):
        result = tool_deveco_ui(action="pinch", work_dir=".")
        self.assertEqual(result.get("type"), "error")

    def test_click_requires_coordinates(self):
        result = tool_deveco_ui(action="click", work_dir=".")
        self.assertEqual(result.get("type"), "error")
        self.assertIn("x and y", result.get("content", ""))

    def test_key_event_rejects_unknown_key(self):
        result = tool_deveco_ui(action="key_event", key="Power", work_dir=".")
        self.assertEqual(result.get("type"), "error")
        self.assertIn("Home", result.get("content", ""))

    def test_dircfling_requires_direction(self):
        result = tool_deveco_ui(action="dircfling", work_dir=".")
        self.assertEqual(result.get("type"), "error")

    def _patch_hdc(self, calls):
        from unittest.mock import patch

        def fake_hdc(args, timeout=30, cwd=None):
            calls.append((list(args), None if cwd is None else str(cwd)))
            if args[:2] == ["file", "recv"] and cwd is not None:
                name = Path(args[2]).name
                dest = Path(cwd) / "images" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(PNG_1x1)
            return {
                "exit_code": 0,
                "stdout": "",
                "stderr": "",
                "duration_ms": 1,
                "truncated": False,
            }

        return patch("core.tools.deveco_ui._hdc", side_effect=fake_hdc)

    def test_screenshot_uses_hdc_screencap_and_recv(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            with self._patch_hdc(calls):
                result = tool_deveco_ui(action="screenshot", screenshot_name="click", work_dir=tmp)
        self.assertEqual(
            calls[0][0],
            ["shell", "uitest", "screenCap", "-p", "/data/local/tmp/click.png"],
        )
        self.assertEqual(calls[1][0], ["file", "recv", "/data/local/tmp/click.png", "images/"])
        self.assertEqual(result.get("type"), "image")
        self.assertTrue(str(result.get("path", "")).endswith("click.png"))

    def test_empty_screenshot_is_retried_then_accepted(self):
        from unittest.mock import patch

        calls = []
        recvs = {"n": 0}

        def fake_hdc(args, timeout=30, cwd=None):
            calls.append(list(args))
            if args[:2] == ["file", "recv"] and cwd is not None:
                recvs["n"] += 1
                dest = Path(cwd) / "images" / Path(args[2]).name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"" if recvs["n"] == 1 else PNG_1x1)
            return {
                "exit_code": 0,
                "stdout": "",
                "stderr": "",
                "duration_ms": 1,
                "truncated": False,
            }

        with tempfile.TemporaryDirectory() as tmp:
            with patch("core.tools.deveco_ui._hdc", side_effect=fake_hdc), patch(
                "core.tools.deveco_ui.time.sleep"
            ):
                result = tool_deveco_ui(action="screenshot", screenshot_name="empty", work_dir=tmp)
            shot = Path(tmp) / "images" / "empty.png"
            self.assertEqual(result.get("type"), "image")
            self.assertTrue(shot.is_file())
            self.assertGreater(shot.stat().st_size, 0)
        self.assertEqual(recvs["n"], 2)
        screencaps = [c for c in calls if c[:3] == ["shell", "uitest", "screenCap"]]
        self.assertEqual(len(screencaps), 2)

    def test_persistent_empty_screenshot_is_an_error(self):
        from unittest.mock import patch

        recvs = {"n": 0}

        def fake_hdc(args, timeout=30, cwd=None):
            if args[:2] == ["file", "recv"] and cwd is not None:
                recvs["n"] += 1
                dest = Path(cwd) / "images" / Path(args[2]).name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"")
            return {
                "exit_code": 0,
                "stdout": "",
                "stderr": "",
                "duration_ms": 1,
                "truncated": False,
            }

        with tempfile.TemporaryDirectory() as tmp:
            with patch("core.tools.deveco_ui._hdc", side_effect=fake_hdc), patch(
                "core.tools.deveco_ui.time.sleep"
            ):
                result = tool_deveco_ui(action="screenshot", screenshot_name="blank", work_dir=tmp)
            self.assertEqual(result.get("type"), "error")
            self.assertIn("empty", result.get("content", ""))
            self.assertFalse((Path(tmp) / "images" / "blank.png").exists())
        self.assertEqual(recvs["n"], 3)

    def test_click_also_requests_screenshot_after_action(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            with self._patch_hdc(calls):
                tool_deveco_ui(action="click", x=10, y=20, screenshot_name="step1", work_dir=tmp)
        self.assertEqual(
            calls[0][0],
            ["shell", "uitest", "uiInput", "click", "10", "20"],
        )
        self.assertEqual(
            calls[1][0],
            ["shell", "uitest", "screenCap", "-p", "/data/local/tmp/step1.png"],
        )
        self.assertEqual(calls[2][0][:2], ["file", "recv"])

    def test_click_without_screenshot_name_skips_screenshot(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            with self._patch_hdc(calls):
                result = tool_deveco_ui(action="click", x=10, y=20, work_dir=tmp)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], ["shell", "uitest", "uiInput", "click", "10", "20"])
        self.assertEqual(result, "click ok at (10, 20)")

    def test_hdc_ui_commands(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            with self._patch_hdc(calls):
                tool_deveco_ui(action="doubleclick", x=1, y=2, work_dir=tmp)
                tool_deveco_ui(action="longclick", x=3, y=4, work_dir=tmp)
                tool_deveco_ui(action="swipe", x=1, y=2, x2=3, y2=4, work_dir=tmp)
                tool_deveco_ui(action="fling", x=1, y=2, x2=3, y2=4, work_dir=tmp)
                tool_deveco_ui(action="drag", x=1, y=2, x2=3, y2=4, work_dir=tmp)
                tool_deveco_ui(action="dircfling", direction="left", work_dir=tmp)
                tool_deveco_ui(action="dircfling", direction="right", work_dir=tmp)
                tool_deveco_ui(action="dircfling", direction="up", work_dir=tmp)
                tool_deveco_ui(action="dircfling", direction="down", work_dir=tmp)
                tool_deveco_ui(action="text", text="hello", work_dir=tmp)
                tool_deveco_ui(action="text", text="hello", x=9, y=8, work_dir=tmp)
        cmds = [item[0] for item in calls]
        self.assertEqual(
            _hdc_command(["shell", "uitest", "uiInput", "click", "10", "20"]),
            ["hdc", "shell", "uitest", "uiInput", "click", "10", "20"],
        )
        self.assertEqual(cmds[0], ["shell", "uitest", "uiInput", "doubleClick", "1", "2"])
        self.assertEqual(cmds[1], ["shell", "uitest", "uiInput", "longClick", "3", "4"])
        self.assertEqual(cmds[2], ["shell", "uitest", "uiInput", "swipe", "1", "2", "3", "4"])
        self.assertEqual(cmds[3], ["shell", "uitest", "uiInput", "fling", "1", "2", "3", "4"])
        self.assertEqual(cmds[4], ["shell", "uitest", "uiInput", "drag", "1", "2", "3", "4"])
        self.assertEqual(cmds[5], ["shell", "uitest", "uiInput", "dircFling", "0"])
        self.assertEqual(cmds[6], ["shell", "uitest", "uiInput", "dircFling", "1"])
        self.assertEqual(cmds[7], ["shell", "uitest", "uiInput", "dircFling", "2"])
        self.assertEqual(cmds[8], ["shell", "uitest", "uiInput", "dircFling", "3"])
        self.assertEqual(cmds[9], ["shell", "uitest", "uiInput", "text", "hello"])
        self.assertEqual(cmds[10], ["shell", "uitest", "uiInput", "inputText", "9", "8", "hello"])

    def test_layout_ignores_screenshot_name(self):
        from unittest.mock import patch

        calls = []

        def fake_cli(args, cwd, timeout=30, max_bytes=8192):
            calls.append(list(args))
            return {
                "exit_code": 0,
                "stdout": "layout text",
                "stderr": "",
                "duration_ms": 1,
                "truncated": False,
            }

        with tempfile.TemporaryDirectory() as tmp:
            with patch("core.tools.deveco_ui.run_devecocli", side_effect=fake_cli):
                result = tool_deveco_ui(
                    action="layout",
                    screenshot_name="should_ignore",
                    work_dir=tmp,
                )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:2], ["ui", "layout"])
        self.assertIsInstance(result, str)
        self.assertIn("layout text", result)

    def test_steps_run_then_one_screenshot_if_named(self):
        calls = []
        steps = [
            {"action": "click", "x": 10, "y": 20},
            {"action": "click", "x": 30, "y": 40},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            with self._patch_hdc(calls):
                tool_deveco_ui(steps=steps, screenshot_name="after", work_dir=tmp)
            self.assertEqual(calls[0][0], ["shell", "uitest", "uiInput", "click", "10", "20"])
            self.assertEqual(calls[1][0], ["shell", "uitest", "uiInput", "click", "30", "40"])
            self.assertEqual(
                calls[2][0],
                ["shell", "uitest", "screenCap", "-p", "/data/local/tmp/after.png"],
            )
            self.assertEqual(calls[3][0][:2], ["file", "recv"])

            calls.clear()
            with self._patch_hdc(calls):
                result = tool_deveco_ui(steps=json.dumps(steps), work_dir=tmp)
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][0], ["shell", "uitest", "uiInput", "click", "10", "20"])
            self.assertEqual(calls[1][0], ["shell", "uitest", "uiInput", "click", "30", "40"])
            self.assertIn("click ok at (10, 20)", result)
            self.assertIn("click ok at (30, 40)", result)

    def test_schema_screenshot_optional_and_steps(self):
        defs = {t["function"]["name"]: t["function"] for t in get_tool_definitions()}
        schema = defs["deveco_ui"]
        required = schema["parameters"].get("required") or []
        self.assertNotIn("screenshot_name", required)
        self.assertIn("steps", schema["parameters"]["properties"])
        desc = schema["description"]
        self.assertNotIn("required on every call", desc.lower())
        self.assertIn("flake", desc.lower())
        self.assertIn("steps", desc.lower())


if __name__ == "__main__":
    unittest.main()
