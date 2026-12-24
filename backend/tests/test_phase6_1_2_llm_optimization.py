"""
Regression tests for Phase 6.1.2: Optimize Local LLM Generation.

Verifies:
1. Ollama payload includes configured OLLAMA_NUM_PREDICT.
2. Default token limit (512) is applied when env var is absent.
3. Invalid OLLAMA_NUM_PREDICT values fall back safely to 512.
4. Timeout and connection-error handling remain intact.
5. Architectural prompt respects MAX_CONTEXT_CHARS without cutting mid-function
   when skipping lower-ranked oversized chunks, and keeps all source citations.
6. Bug-investigation prompt retains all 4 required diagnostic headings concisely.
"""

import os
import unittest
from unittest.mock import MagicMock, patch

import requests

from app.analyzers.bug_investigator import investigate_bug
from app.llm import DEFAULT_NUM_PREDICT, ask_llm, get_ollama_num_predict
from app.rag.qa import MAX_CONTEXT_CHARS, _build_bounded_context, answer_codebase_question


class TestPhase612LlmOptimization(unittest.TestCase):

    @patch("app.llm.requests.post")
    def test_01_default_num_predict_in_payload(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"response": "ok"}
        mock_resp.raise_for_status.return_value = None
        mock_post.return_value = mock_resp

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OLLAMA_NUM_PREDICT", None)
            result = ask_llm("hello")

        self.assertEqual(result, "ok")
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["options"]["num_predict"], DEFAULT_NUM_PREDICT)
        self.assertEqual(payload["options"]["num_predict"], 512)
        self.assertFalse(payload["stream"])
        self.assertEqual(mock_post.call_args.kwargs["timeout"], (5, 120))

    @patch("app.llm.requests.post")
    def test_02_configured_num_predict_in_payload(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"response": "ok"}
        mock_resp.raise_for_status.return_value = None
        mock_post.return_value = mock_resp

        with patch.dict(os.environ, {"OLLAMA_NUM_PREDICT": "384"}):
            ask_llm("hello")

        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["options"]["num_predict"], 384)

    def test_03_invalid_num_predict_falls_back_safely(self):
        for bad_value in ("", "   ", "abc", "0", "-50", "12.5"):
            with patch.dict(os.environ, {"OLLAMA_NUM_PREDICT": bad_value}):
                self.assertEqual(get_ollama_num_predict(), 512, msg=f"Failed for {bad_value!r}")

    @patch("app.llm.requests.post", side_effect=requests.exceptions.Timeout)
    def test_04_timeout_error_preserved(self, _mock_post):
        with self.assertRaises(TimeoutError) as ctx:
            ask_llm("hello")
        self.assertIn("120 seconds", str(ctx.exception))

    @patch("app.llm.requests.post", side_effect=requests.exceptions.ConnectionError)
    def test_05_connection_error_preserved(self, _mock_post):
        with self.assertRaises(ConnectionError) as ctx:
            ask_llm("hello")
        self.assertIn("Could not connect to Ollama", str(ctx.exception))

    def test_06_bounded_context_skips_oversized_chunk_and_preserves_top_chunk(self):
        chunks = [
            {
                "metadata": {"file_path": "a.py", "name": "top_fn", "type": "function", "start_line": 1, "end_line": 10},
                "content": "def top_fn():\n    return 1\n",
                "rrf_score": 0.09,
            },
            {
                "metadata": {"file_path": "big.py", "name": "huge_fn", "type": "function", "start_line": 1, "end_line": 200},
                "content": "def huge_fn():\n" + ("    x = 1\n" * 1000),
                "rrf_score": 0.05,
            },
            {
                "metadata": {"file_path": "b.py", "name": "small_fn", "type": "function", "start_line": 1, "end_line": 5},
                "content": "def small_fn():\n    return 2\n",
                "rrf_score": 0.04,
            },
        ]

        ctx = _build_bounded_context(chunks, max_chars=MAX_CONTEXT_CHARS)
        self.assertIn("def top_fn():", ctx)
        self.assertIn("def small_fn():", ctx)
        self.assertNotIn("def huge_fn():", ctx)
        self.assertLessEqual(len(ctx), MAX_CONTEXT_CHARS + 10)

    @patch("app.rag.qa.ask_llm", return_value="Answer")
    @patch("app.rag.qa.search_hybrid")
    def test_07_architectural_qa_keeps_all_citations_while_bounding_context(self, mock_search, mock_ask):
        chunks = [
            {
                "metadata": {"file_path": f"mod_{i}.py", "name": f"fn_{i}", "type": "function", "start_line": 1, "end_line": 80},
                "content": f"def fn_{i}():\n" + ("    step()\n" * 280),
                "rrf_score": 0.05 - i * 0.001,
                "matched_by": ["vector"],
            }
            for i in range(7)
        ]
        mock_search.return_value = chunks

        res = answer_codebase_question(
            "Explain the architecture and execution flow of this repository.",
            repo_id=None,
            return_sources=True,
        )

        # All 7 source citations preserved
        self.assertEqual(len(res["sources"]), 7)
        prompt = mock_ask.call_args[0][0]
        # Prompt context stays bounded well below the raw ~20k chars
        self.assertLess(len(prompt), 10000)

    @patch("app.analyzers.bug_investigator.ask_llm", return_value="## Root Cause Diagnosis\nDone")
    @patch("app.analyzers.bug_investigator.search_hybrid")
    def test_08_bug_investigator_prompt_remains_complete_and_concise(self, mock_search, mock_ask):
        mock_search.return_value = [
            {
                "metadata": {"file_path": "app/main.py", "name": "run", "type": "function", "start_line": 1, "end_line": 5},
                "content": "def run():\n    return None\n",
                "rrf_score": 0.06,
            }
        ]

        report = investigate_bug("Crash when calling run", error_trace="TypeError: None", repo_id="org/repo")
        prompt = mock_ask.call_args[0][0]

        for heading in (
            "## Root Cause Diagnosis",
            "## Affected Code",
            "## Suggested Fix",
            "## Verification",
        ):
            self.assertIn(heading, prompt)
        self.assertIn("concise", prompt.lower())
        self.assertEqual(report["affected_files"], ["app/main.py"])
        self.assertEqual(len(report["sources"]), 1)


if __name__ == "__main__":
    unittest.main()
