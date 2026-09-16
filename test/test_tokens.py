"""Token counting helpers."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.tokens import IMAGE_TOKENS, count_messages_tokens, count_text


class TokenCountTests(unittest.TestCase):
    def test_cjk_counts_as_one(self):
        self.assertEqual(count_text("你好"), 2)

    def test_messages_are_counted_once(self):
        messages = [
            {"role": "system", "content": "你是助手"},
            {"role": "user", "content": "列出文件"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": "1", "type": "function", "function": {"name": "glob", "arguments": "{}"}}],
            },
            {"role": "tool", "content": "a.kt\nb.kt", "tool_call_id": "1"},
        ]
        n = count_messages_tokens(messages)
        self.assertGreater(n, 0)
        self.assertLess(n, 200)

    def test_image_part_uses_fixed_cost(self):
        messages = [{
            "role": "tool",
            "content": [
                {"type": "text", "text": "Image"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "a" * 10000}},
            ],
        }]
        n = count_messages_tokens(messages)
        self.assertLess(n, IMAGE_TOKENS + 50)


if __name__ == "__main__":
    unittest.main()
