"""
Regression tests for Phase 5.3: Deterministic Storage Paths.

Validates:
1. `CHROMA_DB_DIR` resolves to `<CodeSage root>/chroma_db`.
2. `REPO_MAPS_DIR` and default `get_repo_map_path()` resolve to `<CodeSage root>/repo_maps`.
3. Both paths are identical regardless of process current working directory (e.g. `backend/` or temp dir).
4. Explicit temporary `storage_dir` overrides remain functional without touching default storage.
5. The active `cs_Payal-03_CodeSage_6f11d834` collection remains readable from the canonical root database.
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from app.rag import repo_map, vector_store

EXPECTED_ROOT = Path(__file__).resolve().parents[2]


class TestPhase53StoragePaths(unittest.TestCase):

    def test_01_chroma_and_repo_map_paths_resolve_to_project_root(self):
        self.assertEqual(vector_store.PROJECT_ROOT, EXPECTED_ROOT)
        self.assertEqual(vector_store.CHROMA_DB_DIR, EXPECTED_ROOT / "chroma_db")
        self.assertTrue(vector_store.CHROMA_DB_DIR.is_absolute())

        self.assertEqual(repo_map.PROJECT_ROOT, EXPECTED_ROOT)
        self.assertEqual(repo_map.REPO_MAPS_DIR, EXPECTED_ROOT / "repo_maps")
        self.assertTrue(repo_map.REPO_MAPS_DIR.is_absolute())

    def test_02_paths_are_independent_of_cwd(self):
        orig_cwd = os.getcwd()
        tmp_dir = tempfile.mkdtemp(prefix="codesage_cwd_")
        try:
            for target_cwd in [str(EXPECTED_ROOT / "backend"), tmp_dir]:
                os.chdir(target_cwd)
                self.assertEqual(vector_store.CHROMA_DB_DIR, EXPECTED_ROOT / "chroma_db")
                self.assertEqual(repo_map.REPO_MAPS_DIR, EXPECTED_ROOT / "repo_maps")
                default_map = repo_map.get_repo_map_path("https://github.com/org/example")
                self.assertEqual(default_map.parent, EXPECTED_ROOT / "repo_maps")
        finally:
            os.chdir(orig_cwd)
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_03_explicit_temp_storage_override_preserved(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="codesage_maps_"))
        try:
            rid = "https://github.com/test/storage-override"
            data = {"repo_id": rid, "total_files": 0, "files": []}
            saved = repo_map.save_repository_map(data, repo_id=rid, storage_dir=tmp_dir)
            self.assertEqual(saved.parent, tmp_dir)
            self.assertEqual(repo_map.load_repository_map(rid, storage_dir=tmp_dir), data)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_04_canonical_active_collection_accessible_read_only(self):
        # Non-destructive read-only check on the canonical root database
        coll = vector_store.client.get_collection("cs_Payal-03_CodeSage_6f11d834")
        self.assertGreater(coll.count(), 0)


if __name__ == "__main__":
    unittest.main()
