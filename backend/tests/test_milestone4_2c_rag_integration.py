"""
Unit tests for Milestone 4.2C: Integrate Repository Maps into RAG.

Validates:
1. Architectural queries load and inject the correct repository map.
2. Single-symbol queries do not load or inject the map.
3. Debugging queries do not load or inject the map.
4. Missing maps fall back safely to existing RAG prompt.
5. Corrupted maps fall back safely to existing RAG prompt.
6. Two repositories receive their own respective maps without cross-contamination.
7. Map context remains within the configured compact budget.
8. Retrieved source snippets remain present as primary evidence in the final prompt.
9. Queries without repo_id do not accidentally load any default map.
"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from app.rag.intent import ARCHITECTURAL, SINGLE_SYMBOL, DEBUGGING
from app.rag.qa import answer_codebase_question, generate_qa_prompt
from app.rag.repo_map import build_repository_map, save_repository_map, get_repo_map_path


class TestMilestone42CRAGIntegration(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.storage_dir = Path(self.test_dir)

        # Standard mock code chunks returned by search_hybrid
        self.sample_chunks = [
            {
                "metadata": {
                    "file_path": "backend/app/main.py",
                    "name": "health",
                    "type": "function",
                    "start_line": 24,
                    "end_line": 26,
                },
                "content": "def health():\n    return {'status': 'healthy'}",
                "rrf_score": 0.045,
                "matched_by": ["vector", "bm25"],
            },
            {
                "metadata": {
                    "file_path": "backend/app/llm.py",
                    "name": "ask_llm",
                    "type": "function",
                    "start_line": 15,
                    "end_line": 25,
                },
                "content": "def ask_llm(prompt: str) -> str:\n    return 'mocked answer'",
                "rrf_score": 0.038,
                "matched_by": ["vector"],
            }
        ]

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    @patch("app.rag.qa.ask_llm", return_value="Mocked response")
    @patch("app.rag.qa.search_hybrid")
    def test_01_architectural_query_injects_repo_map(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/my-org/core-arch"

        # Create and save a valid repository map
        files = [
            {"file_path": "backend/app/main.py", "content": '"""API entry."""\ndef health(): pass', "extension": ".py"},
            {"file_path": "frontend/app.py", "content": "import streamlit as st", "extension": ".py"},
        ]
        repo_map = build_repository_map(files, repo_id=repo_id)
        save_repository_map(repo_map, repo_id=repo_id, storage_dir=self.storage_dir)

        # Architectural query
        q = "How does the Streamlit frontend communicate with FastAPI when a user scans a repository?"
        res = answer_codebase_question(q, repo_id=repo_id, storage_dir=self.storage_dir, return_sources=True)

        self.assertIn("answer", res)
        self.assertEqual(len(res["sources"]), 2)

        # Verify the prompt sent to LLM
        prompt_called = mock_ask.call_args[0][0]
        self.assertIn("REPOSITORY STRUCTURE OVERVIEW:", prompt_called)
        self.assertIn("backend/app/", prompt_called)
        self.assertIn("main.py", prompt_called)
        self.assertIn("RETRIEVED CODE CONTEXT:", prompt_called)
        self.assertIn("File: backend/app/main.py", prompt_called)

    @patch("app.rag.qa.ask_llm", return_value="Mocked response")
    @patch("app.rag.qa.search_hybrid")
    def test_02_single_symbol_query_does_not_load_map(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/my-org/symbol-repo"

        files = [{"file_path": "main.py", "content": "def health(): pass", "extension": ".py"}]
        repo_map = build_repository_map(files, repo_id=repo_id)
        save_repository_map(repo_map, repo_id=repo_id, storage_dir=self.storage_dir)

        # Single-symbol query
        q = "Which function handles the /health endpoint?"
        answer_codebase_question(q, repo_id=repo_id, storage_dir=self.storage_dir)

        prompt_called = mock_ask.call_args[0][0]
        self.assertNotIn("REPOSITORY STRUCTURE OVERVIEW:", prompt_called)
        self.assertIn("CODE CONTEXT:", prompt_called)

    @patch("app.rag.qa.ask_llm", return_value="Mocked response")
    @patch("app.rag.qa.search_hybrid")
    def test_03_debugging_query_does_not_load_map(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/my-org/debug-repo"

        files = [{"file_path": "main.py", "content": "def health(): pass", "extension": ".py"}]
        repo_map = build_repository_map(files, repo_id=repo_id)
        save_repository_map(repo_map, repo_id=repo_id, storage_dir=self.storage_dir)

        # Debugging query
        q = "Why is TypeError: unhashable type: 'list' occurring in file 'qa.py', line 45?"
        answer_codebase_question(q, repo_id=repo_id, storage_dir=self.storage_dir)

        prompt_called = mock_ask.call_args[0][0]
        self.assertNotIn("REPOSITORY STRUCTURE OVERVIEW:", prompt_called)
        self.assertIn("CODE CONTEXT:", prompt_called)

    @patch("app.rag.qa.ask_llm", return_value="Mocked response")
    @patch("app.rag.qa.search_hybrid")
    def test_04_missing_map_falls_back_safely(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/my-org/unmapped-repo"

        # Architectural query without any saved map
        q = "Describe the overall system architecture and end-to-end dataflow."
        res = answer_codebase_question(q, repo_id=repo_id, storage_dir=self.storage_dir)

        self.assertEqual(res, "Mocked response")
        prompt_called = mock_ask.call_args[0][0]
        # Should gracefully fall back to standard CODE CONTEXT prompt
        self.assertNotIn("REPOSITORY STRUCTURE OVERVIEW:", prompt_called)
        self.assertIn("CODE CONTEXT:", prompt_called)

    @patch("app.rag.qa.ask_llm", return_value="Mocked response")
    @patch("app.rag.qa.search_hybrid")
    def test_05_corrupted_map_falls_back_safely(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/my-org/corrupt-map-repo"

        # Create corrupted map file
        map_path = get_repo_map_path(repo_id, storage_dir=self.storage_dir)
        map_path.parent.mkdir(parents=True, exist_ok=True)
        map_path.write_text("{bad json, invalid syntax...", encoding="utf-8")

        q = "Explain the workflow and pipeline architecture across modules."
        res = answer_codebase_question(q, repo_id=repo_id, storage_dir=self.storage_dir)

        self.assertEqual(res, "Mocked response")
        prompt_called = mock_ask.call_args[0][0]
        self.assertNotIn("REPOSITORY STRUCTURE OVERVIEW:", prompt_called)
        self.assertIn("CODE CONTEXT:", prompt_called)

    @patch("app.rag.qa.ask_llm", return_value="Mocked response")
    @patch("app.rag.qa.search_hybrid")
    def test_06_two_repositories_receive_respective_maps(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_alice = "https://github.com/alice/project"
        repo_bob = "https://github.com/bob/project"

        files_a = [{"file_path": "alice_service.py", "content": "def alice(): pass", "extension": ".py"}]
        files_b = [{"file_path": "bob_service.py", "content": "def bob(): pass", "extension": ".py"}]

        save_repository_map(build_repository_map(files_a, repo_id=repo_alice), repo_id=repo_alice, storage_dir=self.storage_dir)
        save_repository_map(build_repository_map(files_b, repo_id=repo_bob), repo_id=repo_bob, storage_dir=self.storage_dir)

        q = "Trace the overall architecture and data flow across components."

        # Query Alice
        answer_codebase_question(q, repo_id=repo_alice, storage_dir=self.storage_dir)
        prompt_alice = mock_ask.call_args[0][0]
        self.assertIn("alice_service.py", prompt_alice)
        self.assertNotIn("bob_service.py", prompt_alice)

        # Query Bob
        answer_codebase_question(q, repo_id=repo_bob, storage_dir=self.storage_dir)
        prompt_bob = mock_ask.call_args[0][0]
        self.assertIn("bob_service.py", prompt_bob)
        self.assertNotIn("alice_service.py", prompt_bob)

    @patch("app.rag.qa.ask_llm", return_value="Mocked response")
    @patch("app.rag.qa.search_hybrid")
    def test_07_map_context_remains_within_compact_budget(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/large/repo"

        # Create a large repository with 50 files
        files = [
            {"file_path": f"src/module_{i}.py", "content": f'"""Service {i}"""\ndef f_{i}(): pass', "extension": ".py"}
            for i in range(50)
        ]
        save_repository_map(build_repository_map(files, repo_id=repo_id), repo_id=repo_id, storage_dir=self.storage_dir)

        q = "Trace the end-to-end architecture and pipeline workflow."
        answer_codebase_question(q, repo_id=repo_id, storage_dir=self.storage_dir)

        prompt = mock_ask.call_args[0][0]
        self.assertIn("REPOSITORY STRUCTURE OVERVIEW:", prompt)
        # Verify omission indicator is present due to compact token budget
        self.assertIn("omitted due to token budget", prompt)
        # Verify it did not dump all 50 files
        self.assertNotIn("module_49.py", prompt)

    @patch("app.rag.qa.ask_llm", return_value="Mocked response")
    @patch("app.rag.qa.search_hybrid")
    def test_08_retrieved_source_snippets_remain_present_in_prompt(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/test/evidence-retention"

        files = [{"file_path": "backend/app/main.py", "content": "def health(): pass", "extension": ".py"}]
        save_repository_map(build_repository_map(files, repo_id=repo_id), repo_id=repo_id, storage_dir=self.storage_dir)

        q = "Describe the communication architecture between components."
        answer_codebase_question(q, repo_id=repo_id, storage_dir=self.storage_dir)

        prompt = mock_ask.call_args[0][0]
        # Both structure and exact retrieved code snippets must be present
        self.assertIn("REPOSITORY STRUCTURE OVERVIEW:", prompt)
        self.assertIn("RETRIEVED CODE CONTEXT:", prompt)
        self.assertIn("File: backend/app/main.py", prompt)
        self.assertIn("Symbol: health (function)", prompt)
        self.assertIn("Lines: 24-26", prompt)
        self.assertIn("def health():", prompt)

    @patch("app.rag.qa.ask_llm", return_value="Mocked response")
    @patch("app.rag.qa.search_hybrid")
    def test_09_unspecified_repo_id_does_not_load_default_map(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks

        # Save a map for codesage_default
        default_map = build_repository_map(
            [{"file_path": "default_secret.py", "content": "x = 1", "extension": ".py"}],
            repo_id="codesage_default"
        )
        save_repository_map(default_map, repo_id="codesage_default", storage_dir=self.storage_dir)

        # Call with repo_id=None
        q = "Trace the overall architecture and data flow."
        answer_codebase_question(q, repo_id=None, storage_dir=self.storage_dir)

        prompt = mock_ask.call_args[0][0]
        # Must NOT load default_secret.py
        self.assertNotIn("default_secret.py", prompt)
        self.assertNotIn("REPOSITORY STRUCTURE OVERVIEW:", prompt)


if __name__ == "__main__":
    unittest.main()
