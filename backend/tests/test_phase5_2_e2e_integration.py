"""
Phase 5.2: Automated End-to-End Integration Tests.

Tests the complete scan -> parse -> chunk -> embed/index (ChromaDB + BM25) ->
call graph -> repo map persistence -> intent classification -> grounded QA /
bug investigation pipeline using completely isolated temporary directories.

Never modifies or reads the user's production `chroma_db/` or `repo_maps/`.
Mocks Ollama so no live LLM server is required.
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chromadb

from app.analyzers.bug_investigator import investigate_bug
from app.ingestion.file_loader import scan_repository
from app.rag import vector_store
from app.rag.chunker import create_code_chunks
from app.rag.qa import answer_codebase_question
from app.rag.repo_map import (
    build_repository_map,
    get_repo_identifier,
    get_repo_map_path,
    load_repository_map,
    save_repository_map,
)


def _write_file(base: Path, rel_path: str, content: str):
    target = base / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


class TestPhase52E2EIntegration(unittest.TestCase):

    def setUp(self):
        self.tmp_root = Path(tempfile.mkdtemp(prefix="codesage_p52_"))
        self.chroma_dir = self.tmp_root / "chroma_db"
        self.maps_dir = self.tmp_root / "repo_maps"
        self.repo_a_dir = self.tmp_root / "repo_a"
        self.repo_b_dir = self.tmp_root / "repo_b"

        self.repo_a_id = "https://github.com/test-org/alpha-service"
        self.repo_b_id = "https://github.com/test-org/beta-service"

        # Isolated ChromaDB client & clean BM25 cache
        self.temp_client = chromadb.PersistentClient(path=str(self.chroma_dir))
        self.orig_client = vector_store.client
        self.orig_bm25_cache = dict(vector_store._BM25_CACHE)
        self.orig_active_repo = vector_store.get_active_repo()

        vector_store.client = self.temp_client
        vector_store._BM25_CACHE.clear()

        # Controlled Repo A
        _write_file(self.repo_a_dir, "alpha/__init__.py", "")
        _write_file(
            self.repo_a_dir,
            "alpha/storage.py",
            '"""Alpha persistence layer."""\n\ndef alpha_fetch(item_id):\n    return {"id": item_id}\n',
        )
        _write_file(
            self.repo_a_dir,
            "alpha/service.py",
            (
                '"""Alpha core service."""\n'
                "from alpha.storage import alpha_fetch\n\n"
                "def alpha_compute(item_id):\n"
                "    data = alpha_fetch(item_id)\n"
                "    return data\n"
            ),
        )

        # Controlled Repo B
        _write_file(self.repo_b_dir, "beta/__init__.py", "")
        _write_file(
            self.repo_b_dir,
            "beta/encoder.py",
            '"""Beta encoding helpers."""\n\ndef beta_encode(payload):\n    return str(payload)\n',
        )
        _write_file(
            self.repo_b_dir,
            "beta/pipeline.py",
            (
                '"""Beta transform pipeline."""\n'
                "from beta.encoder import beta_encode\n\n"
                "def beta_transform(payload):\n"
                "    return beta_encode(payload)\n"
            ),
        )

    def tearDown(self):
        vector_store.client = self.orig_client
        vector_store._BM25_CACHE.clear()
        vector_store._BM25_CACHE.update(self.orig_bm25_cache)
        vector_store.set_active_repo(self.orig_active_repo)
        # Drop reference to temp client before cleanup on Windows
        self.temp_client = None
        shutil.rmtree(self.tmp_root, ignore_errors=True)

    def _ingest_repo(self, repo_dir: Path, repo_id: str):
        files = scan_repository(str(repo_dir))
        chunks = create_code_chunks(files)
        vector_store.store_code_chunks(chunks, repo_id=repo_id)
        repo_map = build_repository_map(files, repo_id=repo_id)
        map_path = save_repository_map(repo_map, repo_id=repo_id, storage_dir=self.maps_dir)
        return files, chunks, repo_map, map_path

    @patch("app.rag.qa.ask_llm", return_value="Mocked grounded LLM answer")
    @patch("app.analyzers.bug_investigator.ask_llm", return_value="Mocked diagnosis")
    def test_01_full_pipeline_ingest_persist_and_query_modes(self, mock_bug_llm, mock_qa_llm):
        files, chunks, repo_map, map_path = self._ingest_repo(self.repo_a_dir, self.repo_a_id)

        # A. Ingestion & ChromaDB collection
        self.assertEqual(len(files), 3)
        self.assertGreater(len(chunks), 0)
        expected_coll = vector_store.get_collection_name(self.repo_a_id)
        coll = self.temp_client.get_collection(expected_coll)
        self.assertGreater(coll.count(), 0)

        # B. Repository map & relationship persistence
        self.assertEqual(map_path, get_repo_map_path(self.repo_a_id, storage_dir=self.maps_dir))
        self.assertTrue(map_path.name.startswith(get_repo_identifier(self.repo_a_id)))
        loaded = load_repository_map(self.repo_a_id, storage_dir=self.maps_dir)
        self.assertIsNotNone(loaded)
        self.assertEqual(
            loaded["relationships"]["module_dependencies"]["alpha/service.py"],
            ["alpha/storage.py"],
        )
        self.assertEqual(loaded["relationships"]["stats"]["resolved"], 1)

        # C. Architectural RAG receives map + relationships + retrieved chunks
        arch_res = answer_codebase_question(
            "Explain the execution flow and which functions call alpha_fetch?",
            repo_id=self.repo_a_id,
            return_sources=True,
            storage_dir=self.maps_dir,
        )
        self.assertGreater(len(arch_res["sources"]), 0)
        arch_prompt = mock_qa_llm.call_args[0][0]
        self.assertIn("REPOSITORY STRUCTURE OVERVIEW:", arch_prompt)
        self.assertIn("STATIC CALL & MODULE RELATIONSHIPS:", arch_prompt)
        self.assertIn("call: alpha/service.py:alpha_compute -> alpha/storage.py:alpha_fetch", arch_prompt)
        self.assertIn("RETRIEVED CODE CONTEXT:", arch_prompt)

        # D1. Single-symbol query omits architecture & relationship context
        answer_codebase_question(
            "Where is alpha_fetch defined?",
            repo_id=self.repo_a_id,
            storage_dir=self.maps_dir,
        )
        sym_prompt = mock_qa_llm.call_args[0][0]
        self.assertNotIn("REPOSITORY STRUCTURE OVERVIEW:", sym_prompt)
        self.assertNotIn("STATIC CALL & MODULE RELATIONSHIPS:", sym_prompt)
        self.assertIn("alpha_fetch", sym_prompt)

        # D2. Debugging query omits architecture & relationship context
        answer_codebase_question(
            "Why is alpha_compute raising a KeyError?",
            repo_id=self.repo_a_id,
            storage_dir=self.maps_dir,
        )
        dbg_prompt = mock_qa_llm.call_args[0][0]
        self.assertNotIn("REPOSITORY STRUCTURE OVERVIEW:", dbg_prompt)
        self.assertNotIn("STATIC CALL & MODULE RELATIONSHIPS:", dbg_prompt)

        # D3. Bug investigator retrieves from intended repository
        bug_report = investigate_bug(
            "alpha_fetch returns wrong dictionary",
            error_trace="KeyError: 'id'",
            repo_id=self.repo_a_id,
        )
        self.assertTrue(any(f.startswith("alpha/") for f in bug_report["affected_files"]))
        self.assertFalse(any(f.startswith("beta/") for f in bug_report["affected_files"]))

    @patch("app.rag.qa.ask_llm", return_value="Mocked answer")
    def test_02_two_repository_isolation(self, mock_qa_llm):
        self._ingest_repo(self.repo_a_dir, self.repo_a_id)
        self._ingest_repo(self.repo_b_dir, self.repo_b_id)

        # Architectural query on Repo A returns only A's chunks & relationships
        res_a = answer_codebase_question(
            "Explain the execution flow of this repository.",
            repo_id=self.repo_a_id,
            return_sources=True,
            storage_dir=self.maps_dir,
        )
        prompt_a = mock_qa_llm.call_args[0][0]
        self.assertTrue(all(s["file_path"].startswith("alpha/") for s in res_a["sources"]))
        self.assertIn("alpha/service.py", prompt_a)
        self.assertNotIn("beta/pipeline.py", prompt_a)
        self.assertNotIn("beta_encode", prompt_a)

        # Asking about Repo A's symbol while targeting Repo B MUST NOT return A's data
        res_b = answer_codebase_question(
            "Explain how alpha_compute calls alpha_fetch in this architecture.",
            repo_id=self.repo_b_id,
            return_sources=True,
            storage_dir=self.maps_dir,
        )
        prompt_b = mock_qa_llm.call_args[0][0]
        self.assertTrue(all(s["file_path"].startswith("beta/") for s in res_b["sources"]))
        self.assertIn("beta/pipeline.py", prompt_b)
        self.assertIn("beta_encode", prompt_b)
        self.assertNotIn("alpha/storage.py", prompt_b)
        self.assertNotIn("alpha/service.py", prompt_b)

    def test_03_rescan_updates_persisted_map_and_relationships(self):
        _, _, map_v1, _ = self._ingest_repo(self.repo_a_dir, self.repo_a_id)
        self.assertEqual(map_v1["total_files"], 3)
        self.assertEqual(map_v1["relationships"]["stats"]["resolved"], 1)

        # Add a new Python module calling alpha_compute
        _write_file(
            self.repo_a_dir,
            "alpha/extra_stage.py",
            (
                '"""Extra workflow stage."""\n'
                "from alpha.service import alpha_compute\n\n"
                "def run_extra(item_id):\n"
                "    return alpha_compute(item_id)\n"
            ),
        )

        # Rescan and verify updated persisted map & relationships
        self._ingest_repo(self.repo_a_dir, self.repo_a_id)
        loaded_v2 = load_repository_map(self.repo_a_id, storage_dir=self.maps_dir)

        self.assertEqual(loaded_v2["total_files"], 4)
        self.assertEqual(loaded_v2["relationships"]["stats"]["resolved"], 2)
        self.assertEqual(
            loaded_v2["relationships"]["module_dependencies"]["alpha/extra_stage.py"],
            ["alpha/service.py"],
        )
        self.assertEqual(
            loaded_v2["relationships"]["file_connections"]["alpha/service.py"]["incoming_files"],
            ["alpha/extra_stage.py"],
        )


if __name__ == "__main__":
    unittest.main()
