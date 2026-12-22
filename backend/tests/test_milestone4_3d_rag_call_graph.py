"""
Unit tests for Milestone 4.3D: Call Graph Integration with RAG and QA.

Validates:
1. Architectural prompts include persisted static relationship context.
2. Cross-module dependencies, caller->target calls, and in/out counts are formatted accurately.
3. Missing or corrupt relationship data falls back safely without crashing.
4. Repository isolation is preserved between different repositories.
5. Relationship context respects the compact token budget with omission indicator.
6. Single-symbol queries do not inject map or relationship context.
7. Debugging queries do not inject map or relationship context.
8. Existing `generate_qa_prompt()` callers remain backward-compatible.
9. Ambiguous, external, and unresolved calls are not presented as confirmed calls.
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.rag.qa import answer_codebase_question, generate_qa_prompt
from app.rag.repo_map import (
    build_repository_map,
    generate_compact_relationships_text,
    save_repository_map,
)


class TestMilestone43DRAGCallGraph(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.storage_dir = Path(self.test_dir)
        self.sample_chunks = [
            {
                "metadata": {
                    "file_path": "app/main.py",
                    "name": "run_pipeline",
                    "type": "function",
                    "start_line": 5,
                    "end_line": 12,
                },
                "content": "def run_pipeline():\n    return process(load())",
                "rrf_score": 0.045,
                "matched_by": ["vector", "bm25"],
            }
        ]

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def _build_and_save_repo(self, repo_id, files):
        repo_map = build_repository_map(files, repo_id=repo_id)
        save_repository_map(repo_map, repo_id=repo_id, storage_dir=self.storage_dir)
        return repo_map

    @patch("app.rag.qa.ask_llm", return_value="Mocked architectural answer")
    @patch("app.rag.qa.search_hybrid")
    def test_01_architectural_prompt_includes_relationships(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/org/arch-repo"
        files = [
            {"file_path": "app/__init__.py", "extension": ".py", "content": ""},
            {
                "file_path": "app/main.py",
                "extension": ".py",
                "content": "from app.db import query\ndef run_pipeline():\n    return query()\n",
            },
            {
                "file_path": "app/db.py",
                "extension": ".py",
                "content": "def query():\n    return []\n",
            },
        ]
        self._build_and_save_repo(repo_id, files)

        answer_codebase_question(
            "How does the main module interact with the database module across the repository?",
            repo_id=repo_id,
            storage_dir=self.storage_dir,
        )

        prompt = mock_ask.call_args[0][0]
        self.assertIn("REPOSITORY STRUCTURE OVERVIEW:", prompt)
        self.assertIn("STATIC CALL & MODULE RELATIONSHIPS:", prompt)
        self.assertIn("dep: app/main.py -> app/db.py", prompt)
        self.assertIn("call: app/main.py:run_pipeline -> app/db.py:query", prompt)
        self.assertIn("conn: app/db.py (in: 1, out: 0)", prompt)
        self.assertIn("RETRIEVED CODE CONTEXT:", prompt)
        self.assertIn("not guaranteed runtime execution traces", prompt)

    @patch("app.rag.qa.ask_llm", return_value="Mocked")
    @patch("app.rag.qa.search_hybrid")
    def test_02_missing_or_corrupt_relationships_fall_back_safely(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/org/corrupt-rel"

        # Save a map with malformed relationships
        bad_map = {
            "repo_id": repo_id,
            "total_files": 1,
            "root_components": ["app"],
            "modules": {"app": [{"file_path": "app/main.py", "summary": "Main"}]},
            "files": [{"file_path": "app/main.py", "summary": "Main"}],
            "relationships": "corrupted-not-a-dict",
        }
        save_repository_map(bad_map, repo_id=repo_id, storage_dir=self.storage_dir)

        answer_codebase_question(
            "Explain the overall architecture and flow of this repository.",
            repo_id=repo_id,
            storage_dir=self.storage_dir,
        )

        prompt = mock_ask.call_args[0][0]
        self.assertIn("REPOSITORY STRUCTURE OVERVIEW:", prompt)
        self.assertNotIn("STATIC CALL & MODULE RELATIONSHIPS:", prompt)
        self.assertEqual(generate_compact_relationships_text({}), "")
        self.assertEqual(generate_compact_relationships_text({"relationships": None}), "")

    @patch("app.rag.qa.ask_llm", return_value="Mocked")
    @patch("app.rag.qa.search_hybrid")
    def test_03_repository_isolation(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_a = "https://github.com/org/repo-alpha"
        repo_b = "https://github.com/org/repo-beta"

        self._build_and_save_repo(
            repo_a,
            [
                {"file_path": "svc_a.py", "extension": ".py", "content": "def fa():\n    return 1\n"},
                {"file_path": "main.py", "extension": ".py", "content": "from svc_a import fa\ndef run():\n    fa()\n"},
            ],
        )
        self._build_and_save_repo(
            repo_b,
            [
                {"file_path": "svc_b.py", "extension": ".py", "content": "def fb():\n    return 2\n"},
                {"file_path": "main.py", "extension": ".py", "content": "from svc_b import fb\ndef run():\n    fb()\n"},
            ],
        )

        q = "Explain the control flow and architecture across modules in this repository."
        answer_codebase_question(q, repo_id=repo_a, storage_dir=self.storage_dir)
        prompt_a = mock_ask.call_args[0][0]

        answer_codebase_question(q, repo_id=repo_b, storage_dir=self.storage_dir)
        prompt_b = mock_ask.call_args[0][0]

        self.assertIn("svc_a.py", prompt_a)
        self.assertNotIn("svc_b.py", prompt_a)
        self.assertIn("svc_b.py", prompt_b)
        self.assertNotIn("svc_a.py", prompt_b)

    def test_04_compact_budget_and_omission(self):
        files = [{"file_path": "base.py", "extension": ".py", "content": "def helper():\n    return 1\n"}]
        for i in range(25):
            files.append({
                "file_path": f"mod_{i:02d}.py",
                "extension": ".py",
                "content": f"from base import helper\ndef fn_{i}():\n    return helper()\n",
            })
        repo_map = build_repository_map(files, repo_id="repo-large")

        text = generate_compact_relationships_text(repo_map, max_tokens=80)
        self.assertTrue(text)
        self.assertIn("omitted due to token budget", text)
        self.assertLessEqual(len(text.split()), 75)

        # Tiny budget returns empty string safely
        self.assertEqual(generate_compact_relationships_text(repo_map, max_tokens=10), "")

    @patch("app.rag.qa.ask_llm", return_value="Mocked")
    @patch("app.rag.qa.search_hybrid")
    def test_05_single_symbol_and_debugging_skip_relationships(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/org/skip-rel"
        self._build_and_save_repo(
            repo_id,
            [
                {"file_path": "db.py", "extension": ".py", "content": "def query():\n    return []\n"},
                {"file_path": "main.py", "extension": ".py", "content": "from db import query\ndef run():\n    return query()\n"},
            ],
        )

        # Single-symbol query
        answer_codebase_question("Where is run_pipeline defined?", repo_id=repo_id, storage_dir=self.storage_dir)
        self.assertNotIn("STATIC CALL & MODULE RELATIONSHIPS:", mock_ask.call_args[0][0])

        # Debugging query
        answer_codebase_question("Why does run_pipeline throw a TypeError?", repo_id=repo_id, storage_dir=self.storage_dir)
        self.assertNotIn("STATIC CALL & MODULE RELATIONSHIPS:", mock_ask.call_args[0][0])

    def test_06_generate_qa_prompt_backward_compatibility(self):
        p_plain = generate_qa_prompt("ctx", "q?")
        self.assertIn("CODE CONTEXT:", p_plain)
        self.assertNotIn("REPOSITORY STRUCTURE OVERVIEW:", p_plain)
        self.assertNotIn("STATIC CALL & MODULE RELATIONSHIPS:", p_plain)

        p_map_only = generate_qa_prompt("ctx", "q?", repo_map_text="Repository Structure:\n  app/")
        self.assertIn("REPOSITORY STRUCTURE OVERVIEW:", p_map_only)
        self.assertNotIn("STATIC CALL & MODULE RELATIONSHIPS:", p_map_only)

    def test_07_ambiguous_and_unresolved_not_presented_as_confirmed_calls(self):
        files = [
            {"file_path": "svc_a/app/__init__.py", "extension": ".py", "content": ""},
            {"file_path": "svc_a/app/utils.py", "extension": ".py", "content": "def clean():\n    return 1\n"},
            {"file_path": "svc_b/app/__init__.py", "extension": ".py", "content": ""},
            {"file_path": "svc_b/app/utils.py", "extension": ".py", "content": "def clean():\n    return 2\n"},
            {
                "file_path": "runner.py",
                "extension": ".py",
                "content": """
from app.utils import clean
from missing_mod import ghost

def main():
    clean()
    ghost()
""",
            },
        ]
        repo_map = build_repository_map(files, repo_id="repo-ambig-43d")
        text = generate_compact_relationships_text(repo_map, max_tokens=200)

        self.assertIn("1 ambiguous", text)
        self.assertIn("1 unresolved", text)
        self.assertNotIn("dep:", text)
        self.assertNotIn("call:", text)

    def test_08_architectural_intent_coverage_and_negatives(self):
        from app.rag.intent import classify_query_intent, ARCHITECTURAL, SINGLE_SYMBOL, DEBUGGING

        arch_queries = [
            "Explain the execution flow of this repository.",
            "Which functions call create_user()?",
            "How does authentication interact with the database?",
            "Trace the flow from API endpoint to database.",
            "What modules depend on this service?",
            "Who calls create_user?",
            "What are the callers of scan_repository?",
            "Show me the call graph for indexing.",
        ]
        for q in arch_queries:
            self.assertEqual(classify_query_intent(q), ARCHITECTURAL, f"Expected ARCHITECTURAL for: {q}")

        symbol_queries = [
            "Where is the FastAPI application initialized?",
            "Which function handles the /health endpoint?",
            "Which function creates chunks from parsed symbols and files?",
            "Where is OLLAMA_URL defined?",
            "What is the signature of build_call_graph?",
        ]
        for q in symbol_queries:
            self.assertEqual(classify_query_intent(q), SINGLE_SYMBOL, f"Expected SINGLE_SYMBOL for: {q}")

        debug_queries = [
            "Why is create_user raising a TypeError when called?",
            "Traceback (most recent call last): File 'main.py', line 10, in run",
            "Fix this ImportError in the authentication module.",
        ]
        for q in debug_queries:
            self.assertEqual(classify_query_intent(q), DEBUGGING, f"Expected DEBUGGING for: {q}")

    @patch("app.rag.qa.ask_llm", return_value="Mocked")
    @patch("app.rag.qa.search_hybrid")
    def test_09_new_architectural_intents_inject_relationships(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/org/intent-inject"
        self._build_and_save_repo(
            repo_id,
            [
                {"file_path": "app/__init__.py", "extension": ".py", "content": ""},
                {
                    "file_path": "app/api.py",
                    "extension": ".py",
                    "content": "from app.users import create_user\ndef register():\n    return create_user()\n",
                },
                {
                    "file_path": "app/users.py",
                    "extension": ".py",
                    "content": "def create_user():\n    return {}\n",
                },
            ],
        )

        for q in [
            "Explain the execution flow of this repository.",
            "Which functions call create_user()?",
            "What modules depend on this service?",
        ]:
            answer_codebase_question(q, repo_id=repo_id, storage_dir=self.storage_dir)
            prompt = mock_ask.call_args[0][0]
            self.assertIn("STATIC CALL & MODULE RELATIONSHIPS:", prompt, f"Missing relationships for: {q}")
            self.assertIn("call: app/api.py:register -> app/users.py:create_user", prompt)


if __name__ == "__main__":
    unittest.main()
