"""
Unit tests for Milestone 4.2B: Repository Map Storage and Persistence.

Validates:
1. Save and load a repository map.
2. Save maps for two different repositories and verify isolation.
3. Update an existing repository map.
4. Load a map when no saved map exists.
5. Handle corrupted JSON safely.
6. Ensure storage paths are repository-specific.
7. Verify that a rescan updates the correct map without affecting others.
8. Directory auto-creation for nested storage paths.
"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app.rag.repo_map import (
    build_repository_map,
    delete_repository_map,
    get_repo_identifier,
    get_repo_map_path,
    load_repository_map,
    save_repository_map,
)


class TestMilestone42BPersistence(unittest.TestCase):

    def setUp(self):
        # Create an isolated temporary directory for map storage
        self.test_dir = tempfile.mkdtemp()
        self.storage_dir = Path(self.test_dir)

    def tearDown(self):
        # Clean up temporary test files
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_01_save_and_load_repository_map(self):
        files = [
            {"file_path": "backend/app/main.py", "content": '"""Main API."""\ndef app(): pass', "extension": ".py"},
            {"file_path": "frontend/streamlit_app.py", "content": "import streamlit as st", "extension": ".py"},
            {"file_path": "README.md", "content": "# Documentation", "extension": ".md"},
        ]
        repo_id = "https://github.com/codesage/demo-project"
        original_map = build_repository_map(files, repo_id=repo_id)

        # Save to temporary storage directory
        saved_path = save_repository_map(original_map, repo_id=repo_id, storage_dir=self.storage_dir)
        self.assertTrue(saved_path.exists())
        self.assertTrue(saved_path.is_file())

        # Load back
        loaded_map = load_repository_map(repo_id=repo_id, storage_dir=self.storage_dir)
        self.assertIsNotNone(loaded_map)
        self.assertEqual(loaded_map["repo_id"], repo_id)
        self.assertEqual(loaded_map["total_files"], 3)
        self.assertEqual(set(loaded_map["root_components"]), {"backend", "frontend", "."})
        self.assertEqual(len(loaded_map["files"]), 3)

    def test_02_cross_repository_isolation(self):
        repo_a = "https://github.com/alice/project.git"
        repo_b = "https://github.com/bob/project.git"

        files_a = [{"file_path": "alice.py", "content": "def alice(): pass", "extension": ".py"}]
        files_b = [{"file_path": "bob.py", "content": "def bob(): pass", "extension": ".py"}]

        map_a = build_repository_map(files_a, repo_id=repo_a)
        map_b = build_repository_map(files_b, repo_id=repo_b)

        path_a = save_repository_map(map_a, repo_id=repo_a, storage_dir=self.storage_dir)
        path_b = save_repository_map(map_b, repo_id=repo_b, storage_dir=self.storage_dir)

        # Paths must be completely distinct
        self.assertNotEqual(path_a, path_b)

        # Loading repo A must return repo A's data, never repo B's
        loaded_a = load_repository_map(repo_id=repo_a, storage_dir=self.storage_dir)
        loaded_b = load_repository_map(repo_id=repo_b, storage_dir=self.storage_dir)

        self.assertEqual(loaded_a["repo_id"], repo_a)
        self.assertEqual(loaded_a["files"][0]["file_path"], "alice.py")

        self.assertEqual(loaded_b["repo_id"], repo_b)
        self.assertEqual(loaded_b["files"][0]["file_path"], "bob.py")

        # Deleting repo A leaves repo B intact
        self.assertTrue(delete_repository_map(repo_a, storage_dir=self.storage_dir))
        self.assertIsNone(load_repository_map(repo_a, storage_dir=self.storage_dir))
        self.assertIsNotNone(load_repository_map(repo_b, storage_dir=self.storage_dir))

    def test_03_update_existing_repository_map(self):
        repo_id = "https://github.com/test-org/updating-repo"

        # Initial scan: 2 files
        initial_files = [
            {"file_path": "v1_a.py", "content": "def a(): pass", "extension": ".py"},
            {"file_path": "v1_b.py", "content": "def b(): pass", "extension": ".py"},
        ]
        map_v1 = build_repository_map(initial_files, repo_id=repo_id)
        save_repository_map(map_v1, repo_id=repo_id, storage_dir=self.storage_dir)

        loaded_v1 = load_repository_map(repo_id=repo_id, storage_dir=self.storage_dir)
        self.assertEqual(loaded_v1["total_files"], 2)

        # Rescan: 3 files (one removed, two added)
        updated_files = [
            {"file_path": "v1_a.py", "content": "def a(): pass", "extension": ".py"},
            {"file_path": "v2_c.py", "content": "def c(): pass", "extension": ".py"},
            {"file_path": "v2_d.py", "content": "def d(): pass", "extension": ".py"},
        ]
        map_v2 = build_repository_map(updated_files, repo_id=repo_id)
        save_repository_map(map_v2, repo_id=repo_id, storage_dir=self.storage_dir)

        loaded_v2 = load_repository_map(repo_id=repo_id, storage_dir=self.storage_dir)
        self.assertEqual(loaded_v2["total_files"], 3)
        loaded_paths = [f["file_path"] for f in loaded_v2["files"]]
        self.assertIn("v2_c.py", loaded_paths)
        self.assertIn("v2_d.py", loaded_paths)
        self.assertNotIn("v1_b.py", loaded_paths)

    def test_04_load_when_no_saved_map_exists(self):
        res = load_repository_map(repo_id="non_existent_repo_id", storage_dir=self.storage_dir)
        self.assertIsNone(res)

    def test_05_handle_corrupted_json_safely(self):
        repo_id = "corrupted_repo"
        target_path = get_repo_map_path(repo_id, storage_dir=self.storage_dir)
        target_path.parent.mkdir(parents=True, exist_ok=True)

        # Case A: Truncated / invalid JSON syntax
        with open(target_path, "w", encoding="utf-8") as f:
            f.write('{"repo_id": "corrupted", "incomplete": [1, 2, ')

        loaded_corrupt = load_repository_map(repo_id, storage_dir=self.storage_dir)
        self.assertIsNone(loaded_corrupt)

        # Case B: Empty file
        with open(target_path, "w", encoding="utf-8") as f:
            f.write("")

        loaded_empty = load_repository_map(repo_id, storage_dir=self.storage_dir)
        self.assertIsNone(loaded_empty)

        # Case C: Valid JSON but not a dictionary (e.g. array or integer)
        with open(target_path, "w", encoding="utf-8") as f:
            f.write("[1, 2, 3]")

        loaded_non_dict = load_repository_map(repo_id, storage_dir=self.storage_dir)
        self.assertIsNone(loaded_non_dict)

    def test_06_storage_paths_are_repository_specific(self):
        repos = [
            "https://github.com/company/service-auth.git",
            "https://github.com/company/service-payments.git",
            "C:/Users/dev/local_project",
            "default_repo"
        ]

        paths = [get_repo_map_path(r, storage_dir=self.storage_dir) for r in repos]

        # All generated paths must be distinct and end with .json
        self.assertEqual(len(paths), len(set(paths)))
        for p in paths:
            self.assertEqual(p.suffix, ".json")
            self.assertEqual(p.parent, self.storage_dir)
            self.assertTrue(p.name.startswith("cs_"))

    def test_07_rescan_workflow_updates_correct_map(self):
        repo_target = "https://github.com/active/target-service"
        repo_other = "https://github.com/active/other-service"

        # Scan repo_other
        map_other = build_repository_map(
            [{"file_path": "other.py", "content": "x = 1", "extension": ".py"}],
            repo_id=repo_other
        )
        save_repository_map(map_other, repo_id=repo_other, storage_dir=self.storage_dir)

        # Initial scan of repo_target
        map_target_v1 = build_repository_map(
            [{"file_path": "target.py", "content": "x = 1", "extension": ".py"}],
            repo_id=repo_target
        )
        save_repository_map(map_target_v1, repo_id=repo_target, storage_dir=self.storage_dir)

        # Rescan of repo_target with modified contents
        map_target_v2 = build_repository_map(
            [
                {"file_path": "target.py", "content": "x = 2", "extension": ".py"},
                {"file_path": "target_feature.py", "content": "def feat(): pass", "extension": ".py"}
            ],
            repo_id=repo_target
        )
        save_repository_map(map_target_v2, repo_id=repo_target, storage_dir=self.storage_dir)

        # Verify target is updated to 2 files
        loaded_target = load_repository_map(repo_id=repo_target, storage_dir=self.storage_dir)
        self.assertEqual(loaded_target["total_files"], 2)

        # Verify other repo was untouched and still has 1 file
        loaded_other = load_repository_map(repo_id=repo_other, storage_dir=self.storage_dir)
        self.assertEqual(loaded_other["total_files"], 1)
        self.assertEqual(loaded_other["files"][0]["file_path"], "other.py")

    def test_08_directory_auto_creation(self):
        # Test directory that doesn't exist yet with nested parents
        nested_dir = self.storage_dir / "deep" / "nested" / "maps"
        self.assertFalse(nested_dir.exists())

        sample_map = {"repo_id": "test_nested", "total_files": 0, "files": []}
        saved_path = save_repository_map(sample_map, repo_id="test_nested", storage_dir=nested_dir)

        self.assertTrue(nested_dir.exists())
        self.assertTrue(saved_path.exists())

        loaded = load_repository_map(repo_id="test_nested", storage_dir=nested_dir)
        self.assertEqual(loaded["repo_id"], "test_nested")


if __name__ == "__main__":
    unittest.main()
