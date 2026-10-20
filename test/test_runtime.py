"""Offline tests for runtime, prompts, profiles, and conversation helpers."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.base_agent import (
    is_rate_limit_error,
    is_retryable_llm_error,
    repair_pending_tool_calls,
    retry_backoff_s,
    tool_result_to_api_content,
)
from config.agent_profiles import get_profile
from config.model_config import ModelConfig
from coordinator.conversation_io import jsonl_has_completion_signal, load_conversation_from_jsonl
from coordinator.coordinator import get_project_name, get_versions_from_devspec
from core.conversation import Conversation
from core.prompt_loader import load_prompt
from runtime.harmony import archive_existing_harmony, guess_bundle_name, harmony_app_name, harmony_bundle_name
from runtime.mailbox import AgentMessage, parse_version_signal
from runtime.preflight import find_android_dir, preflight
from runtime.run_store import RunStore
from runtime.spec_gate import validate_comprehension_artifacts


class MailboxTests(unittest.TestCase):
    def test_completed_signal(self):
        self.assertEqual(parse_version_signal("V1.0 development complete"), ("V1.0", "completed"))
        self.assertEqual(parse_version_signal("note V2.0 development complete"), ("V2.0", "completed"))
        self.assertEqual(parse_version_signal("V1.0 版本开发完成"), ("V1.0", "completed"))

    def test_skipped_signal(self):
        self.assertEqual(parse_version_signal("V1.0 repair limit reached, skip"), ("V1.0", "skipped"))
        self.assertEqual(parse_version_signal("V1.0 达修复上限，跳过"), ("V1.0", "skipped"))

    def test_non_signal(self):
        self.assertIsNone(parse_version_signal("please test V1.0"))

    def test_envelope_signal_kind(self):
        msg = AgentMessage(id="1", from_agent="g", to_agent="t", kind="signal", prompt="done")
        self.assertTrue(msg.is_signal())


class SpecGateTests(unittest.TestCase):
    def test_missing_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            errors = validate_comprehension_artifacts(tmp)
        self.assertTrue(any("list.md" in e for e in errors))
        self.assertTrue(any("overview.md" in e for e in errors))
        self.assertTrue(any("DevSpec.md" in e for e in errors))

    def test_pass_when_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "list.md").write_text("- app/Main.kt\n", encoding="utf-8")
            pages = root / "FuncSpec" / "pages"
            pages.mkdir(parents=True)
            (root / "FuncSpec" / "overview.md").write_text("# overview\n", encoding="utf-8")
            (pages / "Home.md").write_text("# Home\n", encoding="utf-8")
            (root / "DevSpec.md").write_text("## V1.0 - 骨架\n", encoding="utf-8")
            self.assertEqual(validate_comprehension_artifacts(tmp), [])

    def test_unread_files_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "list.md").write_text("- app/Main.kt (unread)\n", encoding="utf-8")
            pages = root / "FuncSpec" / "pages"
            pages.mkdir(parents=True)
            (root / "FuncSpec" / "overview.md").write_text("# o\n", encoding="utf-8")
            (pages / "Home.md").write_text("# h\n", encoding="utf-8")
            (root / "DevSpec.md").write_text("## V1.0\n", encoding="utf-8")
            errors = validate_comprehension_artifacts(tmp)
            self.assertTrue(any("unread" in e for e in errors))


class RunStoreTests(unittest.TestCase):
    def test_create_emit_and_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "DevSpec.md").write_text("## V1.0\n", encoding="utf-8")
            store = RunStore.create(str(root), "analyze", extra_manifest={"project_name": "Demo"})
            store.emit("agent_started", agent="code_comprehension")
            store.record_llm_round(
                "code_comprehension", "",
                {"prompt_tokens": 98, "completion_tokens": 2, "total_tokens": 100, "reasoning_tokens": 1},
                15, 1,
                output_tokens=2, reasoning_tokens=1,
            )
            store.record_llm_round(
                "code_comprehension", "",
                {"prompt_tokens": 197, "completion_tokens": 3, "total_tokens": 200, "reasoning_tokens": 1},
                20, 2,
                output_tokens=3, reasoning_tokens=1,
            )
            store.snapshot_artifacts("after_comprehension")
            self.assertTrue((store.root / "events.jsonl").exists())
            self.assertTrue((store.root / "artifacts" / "after_comprehension" / "DevSpec.md").exists())
            metrics = store.load_metrics()
            bucket = metrics["agents"]["code_comprehension"]
            self.assertEqual(bucket["output_tokens"], 5)
            self.assertEqual(bucket["reasoning_tokens"], 2)
            self.assertEqual(bucket["context_tokens"], 200)
            self.assertEqual(bucket["llm_rounds"], 2)
            store.mark_finished()
            self.assertEqual(store.load_state()["status"], "finished")
            self.assertIsNone(RunStore.latest_unfinished(str(root)))

    def test_metrics_by_version_case_and_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunStore.create(str(tmp), "convert")
            store.record_llm_round(
                "code_generation", "V1.0",
                {"prompt_tokens": 900, "completion_tokens": 100, "total_tokens": 1000},
                11, 1, output_tokens=100,
            )
            store.record_llm_round(
                "code_test_executor", "V1.0",
                {"prompt_tokens": 4800, "completion_tokens": 200, "total_tokens": 5000},
                22, 1, output_tokens=200, case="TC-1",
            )
            store.record_tool("code_test_executor", "V1.0", "deveco_ui", 5, case="TC-1")
            store.record_llm_round(
                "image_intro", "",
                {"prompt_tokens": 770, "completion_tokens": 30, "total_tokens": 800},
                8, 1, output_tokens=30, case="Screenshot_1",
            )
            metrics = store.load_metrics()
            self.assertEqual(metrics["agents"]["code_generation"]["context_tokens"], 1000)
            self.assertEqual(metrics["versions"]["V1.0"]["code_generation"]["context_tokens"], 1000)
            self.assertEqual(metrics["versions"]["V1.0"]["code_test_executor"]["TC-1"]["context_tokens"], 5000)
            self.assertEqual(metrics["versions"]["V1.0"]["code_test_executor"]["TC-1"]["tool_calls"], 1)
            self.assertEqual(metrics["agents"]["code_test_executor"]["tool_calls"], 1)
            self.assertEqual(metrics["image_intros"]["Screenshot_1"]["context_tokens"], 800)
            self.assertEqual(metrics["agents"]["image_intro"]["output_tokens"], 30)
            self.assertTrue((store.root / "agents" / "code_generation" / "V1.0" / "spans.jsonl").exists())
            self.assertTrue(
                (store.root / "agents" / "code_test_executor" / "V1.0" / "TC-1" / "spans.jsonl").exists()
            )
            self.assertTrue(
                (store.root / "agents" / "image_intro" / "Screenshot_1" / "spans.jsonl").exists()
            )

    def test_generate_reattaches_analyzed_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunStore.create(str(tmp), "analyze")
            store.save_state(phase="comprehension")
            store.mark_analyzed()
            latest = RunStore.latest(str(tmp))
            self.assertIsNotNone(latest)
            self.assertEqual(latest.run_id, store.run_id)
            self.assertTrue(latest.awaiting_generate())
            latest.continue_command("generate")
            latest.save_state(phase="generation", current_version="V1.0", completed_versions=["V1.0"])
            self.assertFalse(latest.awaiting_generate())
            latest.mark_finished()
            self.assertFalse(RunStore.latest(str(tmp)).awaiting_generate())


class HarmonyHelperTests(unittest.TestCase):
    def test_guess_bundle_from_overview(self):
        with tempfile.TemporaryDirectory() as tmp:
            overview = Path(tmp) / "FuncSpec"
            overview.mkdir()
            (overview / "overview.md").write_text(
                "- applicationId: `com.demo.landing`\n", encoding="utf-8"
            )
            self.assertEqual(guess_bundle_name(tmp, "Landing"), "com.demo.landing")

    def test_guess_bundle_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(guess_bundle_name(tmp, "Landing"), "com.example.landing")
            self.assertEqual(guess_bundle_name(tmp, "Voice-Recorder"), "com.example.voice_recorder")
            self.assertEqual(harmony_bundle_name("weather-none"), "com.example.weather_none")

    def test_app_name_replaces_hyphen(self):
        self.assertEqual(harmony_app_name("Voice-Recorder"), "Voice_Recorder")
        self.assertEqual(harmony_app_name("Landing"), "Landing")

    def test_archive_existing_harmony(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "Demo_Harmony"
            src.mkdir()
            (src / "keep.txt").write_text("x", encoding="utf-8")
            dest = Path(tmp) / "harmony_prev"
            self.assertTrue(archive_existing_harmony(tmp, "Demo", dest))
            self.assertFalse(src.exists())
            self.assertTrue((dest / "keep.txt").exists())


class CoordinatorHelperTests(unittest.TestCase):
    def test_project_name_from_android_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Landing_Android").mkdir()
            self.assertEqual(get_project_name(tmp), "Landing")

    def test_versions_from_devspec(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "DevSpec.md").write_text(
                "# DevSpec\n\n## V1.0 - 主页\n\n## V2.0 - 详情\n",
                encoding="utf-8",
            )
            self.assertEqual(get_versions_from_devspec(tmp), ["V1.0", "V2.0"])

    def test_preflight_missing_android_and_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            errors = preflight(tmp, api_key="", require_api_key=True, require_deveco=False)
        self.assertTrue(any("API key" in e for e in errors))
        self.assertTrue(any("_Android" in e for e in errors))

    def test_find_android_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(find_android_dir(tmp))
            (Path(tmp) / "Foo_Android").mkdir()
            found = find_android_dir(tmp)
            self.assertIsNotNone(found)
            self.assertEqual(found.name, "Foo_Android")


class PromptAndProfileTests(unittest.TestCase):
    def test_load_prompt_replaces_placeholders(self):
        text = load_prompt("code_generation", project_name="Landing", work_dir="W", version="V1.0")
        self.assertIn("Landing", text)
        self.assertIn("V1.0", text)
        self.assertNotIn("{version}", text)
        self.assertIn("`deveco`", text)
        self.assertNotIn("build_check", text)
        self.assertIn("Git Bash", text)
        self.assertIn("API Level 24", text)
        self.assertIn("all passed", text)
        self.assertIn("development complete", text)
        self.assertIn("repair limit reached, skip", text)
        self.assertIn("attempt 2/3", text)
        self.assertIn("Run: full", text)
        self.assertIn("Run: retest", text)
        self.assertIn("Changed files", text)
        self.assertIn("Changed features/pages", text)
        self.assertIn("Intended fixes", text)
        self.assertNotIn("After a fix round, still request a full retest", text)
        self.assertNotIn("Request tests at most 3 times for the same version", text)
        self.assertIn("### Stage 1", text)
        self.assertIn("ImplSpec.md", text)
        self.assertNotIn("PlanSpec.md", text)
        self.assertNotIn("编排层", text)
        self.assertEqual(get_profile("code_generation").available_agents, ["code_test"])
        self.assertEqual(get_profile("code_test").available_agents, ["code_test_executor"])

    def test_comprehension_prompt_requires_sequential_versions(self):
        text = load_prompt("code_comprehension", project_name="Landing", work_dir="W")
        self.assertIn("## V1.0 - Summary", text)
        self.assertIn("## V2.0 - Summary", text)
        self.assertIn("incremented consecutively", text)
        self.assertIn("screenshot", text)
        self.assertIn("Do not include audio", text)
        self.assertIn("(unread)", text)
        self.assertIn("### Stage 1", text)
        self.assertNotIn("编排层", text)
        self.assertNotIn("听不见声音", text)

    def test_unknown_prompt(self):
        self.assertEqual(load_prompt("no_such_agent"), "")

    def test_generation_profile_tools(self):
        profile = get_profile("code_generation")
        self.assertIn("deveco", profile.allowed_tools)
        self.assertNotIn("deveco_ui", profile.allowed_tools)
        cfg = profile.merge_model(ModelConfig(model="base-model", reasoning_effort="low"))
        self.assertEqual(cfg.model, "base-model")

    def test_executor_profile_has_ui_only(self):
        profile = get_profile("code_test_executor")
        self.assertEqual(profile.allowed_tools, ["read", "glob", "grep", "deveco_ui"])
        self.assertEqual(profile.available_agents, [])

    def test_image_intro_profile_omits_grep(self):
        profile = get_profile("image_intro")
        self.assertEqual(profile.allowed_tools, ["read", "write", "glob"])
        self.assertNotIn("grep", profile.allowed_tools)

    def test_test_and_executor_prompts(self):
        test_text = load_prompt("code_test", project_name="Landing", version="V1.0")
        self.assertIn("### Stage 4", test_text)
        self.assertIn("last-turn reply", test_text)
        self.assertNotIn("向代码生成智能体返回", test_text)
        self.assertIn("Do not operate the UI yourself", test_text)
        self.assertIn("all passed", test_text)
        self.assertIn("X/Y passed", test_text)
        self.assertIn("SKIPPED", test_text)
        self.assertIn("FLAKE", test_text)
        self.assertIn("carried", test_text)
        self.assertIn("Run: retest", test_text)
        self.assertIn("Do not clear", test_text)
        self.assertNotIn("all cases from the start", test_text)
        self.assertNotIn("Clear `TestReport", test_text)
        self.assertNotIn("FAIL → stop remaining cases", test_text)
        exec_text = load_prompt("code_test_executor")
        self.assertIn("PageMap", exec_text)
        self.assertNotIn("无 id", exec_text)
        self.assertIn("FLAKE", exec_text)
        self.assertIn("black screen", exec_text)
        self.assertIn("steps", exec_text)
        self.assertIn("2 retries", exec_text)
        self.assertIn("swipe had no effect", exec_text)
        self.assertIn("action miss", exec_text)
        self.assertNotIn("Every `deveco_ui` call must set `screenshot_name`", exec_text)
        intro = load_prompt("image_intro", project_name="Landing")
        self.assertNotIn("`grep`", intro)
        self.assertNotIn("交互要点", intro)
        self.assertNotIn("判断依据", intro)
        self.assertIn("### Stage 1", intro)
        intro_user = (ROOT / "scripts" / "generate_image_intros.py").read_text(encoding="utf-8")
        self.assertNotIn("交互要点", intro_user)
        self.assertNotIn("判断依据", intro_user)


class ConversationHelperTests(unittest.TestCase):
    def test_repair_pending_tool_calls(self):
        conv = Conversation(system_prompt="sys")
        conv.messages.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "call_1", "function": {"name": "read", "arguments": "{}"}}],
        })
        n = repair_pending_tool_calls(conv)
        self.assertEqual(n, 1)
        self.assertEqual(conv.messages[-1]["role"], "tool")
        self.assertIn("Interrupted", conv.messages[-1]["content"])

    def test_tool_result_image_to_api(self):
        content = tool_result_to_api_content({
            "type": "image",
            "mime": "image/png",
            "data": "abc",
            "path": "a.png",
        })
        self.assertIsInstance(content, list)
        self.assertEqual(content[1]["type"], "image_url")
        self.assertIn("base64,abc", content[1]["image_url"]["url"])

    def test_empty_image_is_not_sent_as_url(self):
        content = tool_result_to_api_content({
            "type": "image",
            "mime": "image/png",
            "data": "",
            "path": "empty.png",
        })
        self.assertIsInstance(content, list)
        self.assertEqual(len(content), 1)
        self.assertNotIn("image_url", content[0]["text"])
        self.assertIn("unreadable", content[0]["text"])

    def test_load_jsonl_and_completion_signal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "conv.jsonl"
            path.write_text(
                json.dumps({"role": "system", "content": "sys"}, ensure_ascii=False) + "\n"
                + json.dumps({"role": "user", "content": "hi"}, ensure_ascii=False) + "\n"
                + json.dumps({"role": "assistant", "content": "V1.0 development complete"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

            class Dummy:
                def __init__(self):
                    self.conversation = Conversation(system_prompt="already")
                    self._system_logged = False

            agent = Dummy()
            self.assertTrue(load_conversation_from_jsonl(agent, path))
            self.assertTrue(agent._system_logged)
            self.assertEqual(agent.conversation.messages[0]["role"], "user")
            self.assertTrue(jsonl_has_completion_signal(path, "V1.0"))
            self.assertFalse(jsonl_has_completion_signal(path, "V2.0"))

    def test_omitted_image_url_is_not_sent_to_api(self):
        conv = Conversation(system_prompt="sys")
        conv.add_tool_result("call_1", [
            {"type": "text", "text": "Image: missing.png"},
            {"type": "image_url", "image_url": {"url": "[omitted base64]"}},
        ])
        api = conv.to_api_messages()
        tool = api[1]
        self.assertEqual(tool["role"], "tool")
        urls = [
            part.get("image_url", {}).get("url")
            for part in tool["content"]
            if isinstance(part, dict) and part.get("type") == "image_url"
        ]
        self.assertEqual(urls, [])
        self.assertIn("Image: missing.png", tool["content"][0]["text"])

    def test_omitted_image_url_restored_from_disk(self):
        import tempfile
        from pathlib import Path

        png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
            b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with tempfile.TemporaryDirectory() as tmp:
            shot = Path(tmp) / "shot.png"
            shot.write_bytes(png)
            conv = Conversation(system_prompt="sys", work_dir=tmp)
            conv.add_tool_result("call_1", [
                {"type": "text", "text": f"Image: {shot}"},
                {"type": "image_url", "image_url": {"url": "[omitted base64]"}},
            ])
            api = conv.to_api_messages()
            url = api[1]["content"][1]["image_url"]["url"]
            self.assertTrue(url.startswith("data:image/png;base64,"))
            self.assertNotIn("[omitted", url)

    def test_empty_image_file_is_not_reloaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            shot = Path(tmp) / "shot.png"
            shot.write_bytes(b"")
            conv = Conversation(system_prompt="sys", work_dir=tmp)
            conv.add_tool_result("call_1", [
                {"type": "text", "text": f"Image: {shot}"},
                {"type": "image_url", "image_url": {"url": "[omitted base64]"}},
            ])
            api = conv.to_api_messages()
            urls = [
                part.get("image_url", {}).get("url")
                for part in api[1]["content"]
                if isinstance(part, dict) and part.get("type") == "image_url"
            ]
            self.assertEqual(urls, [])

    def test_to_api_messages_strips_local_fields(self):
        conv = Conversation(system_prompt="sys")
        conv.messages.append({
            "role": "assistant",
            "content": None,
            "reasoning_content": "think silently",
            "tool_calls": [{
                "id": "call_1",
                "type": "function",
                "index": 0,
                "function": {"name": "write", "arguments": "{}"},
            }],
        })
        conv.add_tool_result("call_1", "ok")
        api = conv.to_api_messages()
        assistant = api[1]
        self.assertNotIn("reasoning_content", assistant)
        self.assertNotIn("index", assistant["tool_calls"][0])
        self.assertEqual(assistant["tool_calls"][0]["function"]["name"], "write")
        self.assertEqual(api[2]["role"], "tool")

    def test_retryable_timeout_error(self):
        self.assertTrue(is_retryable_llm_error(TimeoutError("Request timed out.")))
        self.assertTrue(
            is_retryable_llm_error(
                RuntimeError("peer closed connection without sending complete message body (incomplete chunked read)")
            )
        )
        self.assertFalse(is_retryable_llm_error(ValueError("bad args")))

    def test_rate_limit_backoff(self):
        err = RuntimeError("Error code: 429 - usage allocated quota exceeded")
        self.assertTrue(is_rate_limit_error(err))
        self.assertTrue(is_retryable_llm_error(err))
        self.assertEqual(retry_backoff_s(err, 1), 20.0)
        self.assertEqual(retry_backoff_s(err, 2), 40.0)
        self.assertEqual(retry_backoff_s(TimeoutError("Request timed out."), 1), 2.0)


if __name__ == "__main__":
    unittest.main()
