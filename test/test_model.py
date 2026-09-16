"""ModelConfig tests. Live API call is skipped unless A2H_LIVE_MODEL_TEST=1."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.model_config import ModelConfig


class ModelConfigTests(unittest.TestCase):
    def test_defaults(self):
        cfg = ModelConfig()
        self.assertTrue(cfg.enable_thinking)
        self.assertEqual(cfg.reasoning_effort, "xhigh")
        self.assertEqual(cfg.base_url, "https://api.mmapi.wiki/v1")
        self.assertEqual(cfg.request_timeout, 3600.0)

    def test_max_reasoning_effort_aliases_xhigh(self):
        self.assertEqual(ModelConfig(reasoning_effort="max").reasoning_effort, "xhigh")

    def test_resolved_api_key_prefers_explicit(self):
        cfg = ModelConfig(api_key="explicit-key")
        with patch.dict(os.environ, {"A2H_API_KEY": "env-key"}, clear=False):
            self.assertEqual(cfg.resolved_api_key(), "explicit-key")

    def test_resolved_api_key_from_env(self):
        cfg = ModelConfig(api_key="")
        with patch.dict(os.environ, {"A2H_API_KEY": "from-a2h", "OPENAI_API_KEY": "from-openai"}):
            self.assertEqual(cfg.resolved_api_key(), "from-a2h")

    def test_resolved_api_key_falls_back_to_openai(self):
        cfg = ModelConfig(api_key="")
        env = {"OPENAI_API_KEY": "from-openai"}
        env.pop("A2H_API_KEY", None)
        with patch.dict(os.environ, env, clear=True):
            os.environ["OPENAI_API_KEY"] = "from-openai"
            with patch("config.model_config._dotenv_get", return_value=""):
                self.assertEqual(cfg.resolved_api_key(), "from-openai")

    def test_resolved_api_key_from_dotenv(self):
        cfg = ModelConfig(api_key="")
        with patch.dict(os.environ, {}, clear=True):
            with patch(
                "config.model_config._dotenv_get",
                side_effect=lambda name: "from-dotenv" if name == "A2H_API_KEY" else "",
            ):
                self.assertEqual(cfg.resolved_api_key(), "from-dotenv")

    def test_empty_cli_key_prefers_dotenv_over_stale_openai(self):
        cfg = ModelConfig(api_key="")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "stale-openai"}, clear=True):
            with patch(
                "config.model_config._dotenv_get",
                side_effect=lambda name: "from-dotenv" if name == "A2H_API_KEY" else "",
            ):
                self.assertEqual(cfg.resolved_api_key(), "from-dotenv")


@unittest.skipUnless(os.environ.get("A2H_LIVE_MODEL_TEST") == "1", "set A2H_LIVE_MODEL_TEST=1 to hit the API")
class LiveModelTests(unittest.TestCase):
    def test_chat_completions_hello(self):
        from config.model_config import create_client

        cfg = ModelConfig()
        self.assertTrue(cfg.resolved_api_key(), "need A2H_API_KEY for live test")
        client = create_client(cfg)
        response = client.chat.completions.create(
            model=cfg.model,
            messages=[{"role": "user", "content": "Reply with the single word pong."}],
            max_tokens=16,
        )
        text = (response.choices[0].message.content or "").lower()
        self.assertTrue(text.strip())


if __name__ == "__main__":
    unittest.main()
