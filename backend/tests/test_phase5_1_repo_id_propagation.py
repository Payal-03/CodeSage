"""
Regression tests for Phase 5.1: Repository ID Propagation Fix.

Validates:
1. Streamlit stores returned `repo_id` from `/repository/scan` and includes it in
   `/repository/ask` and `/repository/investigate-bug` payloads (without inventing one).
2. `/repository/ask` resolves `repo_id` once at the API boundary (falling back to
   `get_active_repo()` only when omitted) and passes it to `answer_codebase_question()`.
3. `/repository/investigate-bug` resolves `repo_id` once at the API boundary and passes
   it to `investigate_bug()`.
4. Architectural QA passes the exact same `repo_id` to both `search_hybrid()` and
   `load_repository_map()`.
5. Direct `answer_codebase_question(q, repo_id=None)` never reads `_ACTIVE_REPO` or
   loads another repository's map.
6. `investigate_bug()` passes the intended `repo_id` to `search_hybrid()`.
7. Explicit `repo_id` always takes precedence over `_ACTIVE_REPO`.
"""

import py_compile
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.analyzers.bug_investigator import investigate_bug
from app.main import app
from app.rag.qa import answer_codebase_question
from app.rag.repo_map import build_repository_map, save_repository_map


class TestPhase51RepoIdPropagation(unittest.TestCase):

    def setUp(self):
        self.client = TestClient(app)
        self.test_dir = tempfile.mkdtemp()
        self.storage_dir = Path(self.test_dir)
        self.sample_chunks = [
            {
                "metadata": {
                    "file_path": "app/main.py",
                    "name": "run",
                    "type": "function",
                    "start_line": 1,
                    "end_line": 5,
                },
                "content": "def run():\n    return True",
                "rrf_score": 0.05,
                "matched_by": ["vector"],
            }
        ]

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_01_streamlit_stores_and_forwards_repo_id(self):
        st_path = Path("frontend/streamlit_app.py")
        py_compile.compile(str(st_path), doraise=True)
        src = st_path.read_text(encoding="utf-8")

        # Stores exact repo_id returned by scan API separately from display URL
        self.assertIn('st.session_state.repo_id = None', src)
        self.assertIn('st.session_state.repo_id = data.get("repo_id")', src)
        # Forwards repo_id conditionally (no invented fallback) to both ask and investigate-bug
        self.assertEqual(src.count('if st.session_state.repo_id:'), 2)
        self.assertEqual(src.count('payload["repo_id"] = st.session_state.repo_id'), 2)

    @patch("app.rag.qa.answer_codebase_question")
    @patch("app.rag.vector_store.get_active_repo", return_value="https://github.com/org/active-repo")
    def test_02_api_ask_resolves_and_forwards_repo_id(self, mock_active, mock_qa):
        mock_qa.return_value = {"answer": "ok", "sources": []}

        # Explicit repo_id overrides _ACTIVE_REPO
        res_explicit = self.client.post(
            "/repository/ask",
            json={"question": "Where is run?", "repo_id": "  https://github.com/org/explicit-repo  "},
        )
        self.assertEqual(res_explicit.status_code, 200)
        self.assertEqual(mock_qa.call_args.kwargs["repo_id"], "https://github.com/org/explicit-repo")

        # Omitted repo_id resolves _ACTIVE_REPO once at API boundary
        res_fallback = self.client.post("/repository/ask", json={"question": "Where is run?"})
        self.assertEqual(res_fallback.status_code, 200)
        self.assertEqual(mock_qa.call_args.kwargs["repo_id"], "https://github.com/org/active-repo")

    @patch("app.analyzers.bug_investigator.investigate_bug")
    @patch("app.rag.vector_store.get_active_repo", return_value="https://github.com/org/active-repo")
    def test_03_api_investigate_bug_resolves_and_forwards_repo_id(self, mock_active, mock_inv):
        mock_inv.return_value = {"diagnosis": "ok", "affected_files": [], "sources": []}

        # Explicit repo_id overrides _ACTIVE_REPO
        res_explicit = self.client.post(
            "/repository/investigate-bug",
            json={"bug_description": "crash", "repo_id": "https://github.com/org/explicit-repo"},
        )
        self.assertEqual(res_explicit.status_code, 200)
        self.assertEqual(mock_inv.call_args.kwargs["repo_id"], "https://github.com/org/explicit-repo")

        # Omitted repo_id resolves _ACTIVE_REPO once at API boundary
        res_fallback = self.client.post(
            "/repository/investigate-bug",
            json={"bug_description": "crash"},
        )
        self.assertEqual(res_fallback.status_code, 200)
        self.assertEqual(mock_inv.call_args.kwargs["repo_id"], "https://github.com/org/active-repo")

    @patch("app.rag.qa.ask_llm", return_value="Mocked")
    @patch("app.rag.qa.search_hybrid")
    @patch("app.rag.repo_map.load_repository_map")
    def test_04_architectural_qa_uses_same_repo_id_for_search_and_map(self, mock_load, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/org/target-repo"
        mock_load.return_value = build_repository_map(
            [{"file_path": "app/main.py", "extension": ".py", "content": "def run(): pass"}],
            repo_id=repo_id,
        )

        answer_codebase_question(
            "Explain the architecture and execution flow of this repository.",
            repo_id=repo_id,
            storage_dir=self.storage_dir,
        )

        self.assertEqual(mock_search.call_args.kwargs["repo_id"], repo_id)
        self.assertEqual(mock_load.call_args.kwargs["repo_id"], repo_id)

    @patch("app.rag.qa.ask_llm", return_value="Mocked")
    @patch("app.rag.qa.search_hybrid")
    @patch("app.rag.vector_store.get_active_repo", return_value="https://github.com/org/other-repo")
    def test_05_missing_repo_id_in_qa_does_not_load_other_repo_map(self, mock_active, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        other_repo = "https://github.com/org/other-repo"
        other_map = build_repository_map(
            [{"file_path": "secret_other.py", "extension": ".py", "content": "def secret(): pass"}],
            repo_id=other_repo,
        )
        save_repository_map(other_map, repo_id=other_repo, storage_dir=self.storage_dir)

        answer_codebase_question(
            "Explain the architecture and execution flow of this repository.",
            repo_id=None,
            storage_dir=self.storage_dir,
        )

        prompt = mock_ask.call_args[0][0]
        self.assertNotIn("secret_other.py", prompt)
        self.assertNotIn("REPOSITORY STRUCTURE OVERVIEW:", prompt)

    @patch("app.analyzers.bug_investigator.ask_llm", return_value="Mocked diagnosis")
    @patch("app.analyzers.bug_investigator.search_hybrid")
    def test_06_bug_investigator_retrieves_from_intended_repo(self, mock_search, mock_ask):
        mock_search.return_value = self.sample_chunks
        repo_id = "https://github.com/org/bug-repo"

        investigate_bug("Null pointer crash", error_trace="TypeError: None", repo_id=repo_id)

        self.assertEqual(mock_search.call_args.kwargs["repo_id"], repo_id)


if __name__ == "__main__":
    unittest.main()
