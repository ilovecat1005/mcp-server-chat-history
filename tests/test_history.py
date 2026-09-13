import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mcp_server_chat_history import history  # noqa: E402

T = 1750000000.0

CHATGPT = [
    {
        "title": "Python pandas 問題",
        "create_time": T,
        "mapping": {
            "a": {"message": {"author": {"role": "user"}, "create_time": T, "content": {"parts": ["怎麼合併兩個 dataframe？"]}}},
            "b": {"message": {"author": {"role": "assistant"}, "create_time": T + 10, "content": {"parts": ["用 pd.merge"]}}},
            "s": {"message": {"author": {"role": "system"}, "content": {"parts": ["sys"]}}},
        },
    },
    {
        "title": "東京旅行",
        "create_time": T + 86400,
        "mapping": {"a": {"message": {"author": {"role": "user"}, "create_time": T + 86400, "content": {"parts": ["五天行程建議"]}}}},
    },
]

CLAUDE = [
    {
        "name": "MRT edge detection",
        "created_at": "2025-06-01T08:00:00.123456Z",
        "chat_messages": [
            {"sender": "human", "created_at": "2025-06-01T08:00:00.123456Z", "text": "邊緣偵測用 Canny 還是 Sobel？"},
            {"sender": "assistant", "created_at": "2025-06-01T08:00:30Z", "content": [{"type": "text", "text": "先試 Canny。"}]},
        ],
    }
]


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.convs = history.parse_conversations(CHATGPT, "chatgpt")
        self.cconvs = history.parse_conversations(CLAUDE, "claude")

    def test_detect(self):
        self.assertEqual(history.detect_format(CHATGPT), "chatgpt")
        self.assertEqual(history.detect_format(CLAUDE), "claude")
        self.assertIsNone(history.detect_format([{"x": 1}]))
        self.assertIsNone(history.detect_format("nope"))

    def test_parse_chatgpt_skips_system(self):
        self.assertEqual(len(self.convs), 2)
        self.assertEqual(len(self.convs[0]["messages"]), 2)
        self.assertEqual(self.convs[0]["title"], "Python pandas 問題")

    def test_parse_claude_content_blocks(self):
        self.assertEqual(len(self.cconvs[0]["messages"]), 2)
        expected = int(datetime_utc("2025-06-01T08:00:00.123+00:00") * 1000)
        self.assertEqual(self.cconvs[0]["created_at"], expected)

    def test_search_finds_and_formats(self):
        r = history.search(self.convs, "dataframe")
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["title"], "Python pandas 問題")
        self.assertIn("dataframe", r[0]["hits"][0]["snippet"])
        self.assertTrue(history.search(self.convs, "") == [])
        self.assertEqual(history.search(self.convs, "DATAFRAME")[0]["title"], "Python pandas 問題")

    def test_search_only_my_messages(self):
        r = history.search(self.cconvs, "canny", only_my_messages=True)
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["hits"][0]["role"], "user")

    def test_conversation_text(self):
        text = history.conversation_text(self.convs[0])
        self.assertIn("# Python pandas 問題", text)
        self.assertIn("**我：**", text)
        self.assertIn("pd.merge", text)

    def test_list_summaries(self):
        s = history.list_summaries(self.convs)
        self.assertIn("Python pandas 問題", s)
        self.assertIn("東京旅行", s)

    def test_load_from_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(CHATGPT, f, ensure_ascii=False)
            path = f.name
        try:
            fmt, convs = history.load(path)
            self.assertEqual(fmt, "chatgpt")
            self.assertEqual(len(convs), 2)
        finally:
            os.unlink(path)


def datetime_utc(iso):
    from datetime import datetime
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


if __name__ == "__main__":
    unittest.main()
