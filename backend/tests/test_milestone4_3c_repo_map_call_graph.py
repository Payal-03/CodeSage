"""
Unit tests for Milestone 4.3C: Call Graph Integration with Repository Map.

Validates:
1. Relationship information is embedded in repository maps while preserving existing fields.
2. Cross-module calls populate `module_dependencies` and `resolved_calls`.
3. Incoming and outgoing file connections are accurately recorded.
4. Ambiguous, external, and unresolved calls are excluded from confirmed dependencies.
5. Missing, empty, and malformed call graph data are handled safely.
6. Repository isolation (including rejecting mismatched `call_graph["repo_id"]` and persistence).
7. Deterministic output regardless of input file ordering.
8. Compactness (does not duplicate raw call graph `nodes` or unresolved edge records).
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from app.rag.repo_map import (
    build_repository_map,
    load_repository_map,
    save_repository_map,
    summarize_call_graph_relationships,
)


class TestMilestone43CRepoMapCallGraph(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.storage_dir = Path(self.test_dir)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_01_relationship_info_and_existing_fields_preserved(self):
        files = [
            {
                "file_path": "backend/app/__init__.py",
                "extension": ".py",
                "content": "",
            },
            {
                "file_path": "backend/app/main.py",
                "extension": ".py",
                "content": """\"\"\"API entry point.\"\"\"
from app.rag.chunker import create_code_chunks

def scan():
    return create_code_chunks([])
""",
            },
            {
                "file_path": "backend/app/rag/__init__.py",
                "extension": ".py",
                "content": "",
            },
            {
                "file_path": "backend/app/rag/chunker.py",
                "extension": ".py",
                "content": "def create_code_chunks(items):\n    return items\n",
            },
        ]

        repo_map = build_repository_map(files, repo_id="repo-43c-basic")

        # Existing fields preserved
        self.assertEqual(repo_map["repo_id"], "repo-43c-basic")
        self.assertEqual(repo_map["total_files"], 4)
        self.assertIn("backend", repo_map["root_components"])
        self.assertIn("modules", repo_map)
        self.assertIn("files", repo_map)

        # Relationships present and compact (no raw `nodes` dump)
        rels = repo_map["relationships"]
        self.assertIn("stats", rels)
        self.assertIn("module_dependencies", rels)
        self.assertIn("resolved_calls", rels)
        self.assertIn("file_connections", rels)
        self.assertIn("unresolved_summary", rels)
        self.assertNotIn("nodes", rels)

        # Cross-module call resolved
        self.assertEqual(rels["stats"]["resolved"], 1)
        self.assertEqual(
            rels["module_dependencies"]["backend/app/main.py"],
            ["backend/app/rag/chunker.py"],
        )
        self.assertEqual(
            rels["resolved_calls"],
            [
                {
                    "caller": "backend/app/main.py:scan",
                    "target": "backend/app/rag/chunker.py:create_code_chunks",
                    "caller_file": "backend/app/main.py",
                    "target_file": "backend/app/rag/chunker.py",
                    "resolution_kind": "from_import",
                }
            ],
        )

    def test_02_incoming_and_outgoing_file_connections(self):
        files = [
            {
                "file_path": "app/__init__.py",
                "extension": ".py",
                "content": "",
            },
            {
                "file_path": "app/main.py",
                "extension": ".py",
                "content": """
from app.loader import load
from app.processor import process

def run():
    data = load()
    return process(data)
""",
            },
            {
                "file_path": "app/loader.py",
                "extension": ".py",
                "content": "def load():\n    return []\n",
            },
            {
                "file_path": "app/processor.py",
                "extension": ".py",
                "content": """
from app.loader import load

def process(x):
    return x or load()
""",
            },
        ]

        rels = build_repository_map(files, repo_id="repo-43c-conn")["relationships"]
        conns = rels["file_connections"]

        self.assertEqual(conns["app/main.py"]["outgoing_files"], ["app/loader.py", "app/processor.py"])
        self.assertEqual(conns["app/main.py"]["incoming_files"], [])
        self.assertEqual(conns["app/main.py"]["outgoing_count"], 2)
        self.assertEqual(conns["app/main.py"]["incoming_count"], 0)

        self.assertEqual(conns["app/loader.py"]["outgoing_files"], [])
        self.assertEqual(conns["app/loader.py"]["incoming_files"], ["app/main.py", "app/processor.py"])
        self.assertEqual(conns["app/loader.py"]["incoming_count"], 2)

        self.assertEqual(conns["app/processor.py"]["outgoing_files"], ["app/loader.py"])
        self.assertEqual(conns["app/processor.py"]["incoming_files"], ["app/main.py"])

    def test_03_ambiguous_external_unresolved_not_confirmed_dependencies(self):
        files = [
            {"file_path": "svc_a/app/__init__.py", "extension": ".py", "content": ""},
            {"file_path": "svc_a/app/utils.py", "extension": ".py", "content": "def clean():\n    return 1\n"},
            {"file_path": "svc_b/app/__init__.py", "extension": ".py", "content": ""},
            {"file_path": "svc_b/app/utils.py", "extension": ".py", "content": "def clean():\n    return 2\n"},
            {
                "file_path": "runner.py",
                "extension": ".py",
                "content": """
import os
from app.utils import clean
from missing_local_pkg import ghost

def main(x):
    os.path.join("a", "b")
    len(x)
    clean()
    ghost()
""",
            },
        ]

        rels = build_repository_map(files, repo_id="repo-43c-filter")["relationships"]

        self.assertEqual(rels["resolved_calls"], [])
        self.assertEqual(rels["module_dependencies"], {})
        self.assertEqual(rels["file_connections"], {})

        self.assertEqual(rels["stats"]["resolved"], 0)
        self.assertEqual(rels["stats"]["ambiguous"], 1)
        self.assertEqual(rels["stats"]["external"], 2)
        self.assertEqual(rels["stats"]["unresolved"], 1)
        self.assertEqual(rels["unresolved_summary"], {"ambiguous": 1, "external": 2, "unresolved": 1})

    def test_04_missing_empty_and_malformed_graph_data(self):
        # Empty files list
        empty_map = build_repository_map([], repo_id="empty")
        self.assertEqual(empty_map["relationships"]["stats"]["total_calls"], 0)
        self.assertEqual(empty_map["relationships"]["resolved_calls"], [])

        # Missing / invalid graph inputs to helper
        for bad_input in [None, {}, [], "invalid", {"edges": "not-a-list"}, {"edges": [None, 123, {"status": "weird"}]}]:
            res = summarize_call_graph_relationships(bad_input, repo_id="r1")
            self.assertEqual(res["stats"]["total_calls"], 0)
            self.assertEqual(res["module_dependencies"], {})
            self.assertEqual(res["resolved_calls"], [])
            self.assertEqual(res["file_connections"], {})

    def test_05_repository_isolation_and_persistence(self):
        repo_a = "https://github.com/org/repo-a"
        repo_b = "https://github.com/org/repo-b"

        files_a = [
            {"file_path": "a_helper.py", "extension": ".py", "content": "def helper_a():\n    return 1\n"},
            {"file_path": "main.py", "extension": ".py", "content": "from a_helper import helper_a\ndef run():\n    helper_a()\n"},
        ]
        files_b = [
            {"file_path": "b_helper.py", "extension": ".py", "content": "def helper_b():\n    return 2\n"},
            {"file_path": "main.py", "extension": ".py", "content": "from b_helper import helper_b\ndef run():\n    helper_b()\n"},
        ]

        map_a = build_repository_map(files_a, repo_id=repo_a)
        map_b = build_repository_map(files_b, repo_id=repo_b)

        save_repository_map(map_a, repo_id=repo_a, storage_dir=self.storage_dir)
        save_repository_map(map_b, repo_id=repo_b, storage_dir=self.storage_dir)

        loaded_a = load_repository_map(repo_id=repo_a, storage_dir=self.storage_dir)
        loaded_b = load_repository_map(repo_id=repo_b, storage_dir=self.storage_dir)

        self.assertEqual(loaded_a["relationships"]["module_dependencies"]["main.py"], ["a_helper.py"])
        self.assertEqual(loaded_b["relationships"]["module_dependencies"]["main.py"], ["b_helper.py"])

        # Mismatched call_graph repo_id must be rejected safely
        mismatched = summarize_call_graph_relationships(
            {
                "repo_id": repo_a,
                "edges": [
                    {
                        "caller_id": "main.py:run",
                        "target_id": "a_helper.py:helper_a",
                        "caller_file": "main.py",
                        "target_file": "a_helper.py",
                        "status": "resolved",
                        "resolution_kind": "from_import",
                    }
                ],
            },
            repo_id=repo_b,
        )
        self.assertEqual(mismatched["resolved_calls"], [])
        self.assertEqual(mismatched["module_dependencies"], {})

    def test_06_deterministic_output(self):
        files = [
            {"file_path": "mod_a.py", "extension": ".py", "content": "def fa():\n    return 1\n"},
            {"file_path": "mod_b.py", "extension": ".py", "content": "from mod_a import fa\ndef fb():\n    return fa()\n"},
            {"file_path": "mod_c.py", "extension": ".py", "content": "from mod_b import fb\nfrom mod_a import fa\ndef fc():\n    return fa() + fb()\n"},
        ]

        map_1 = build_repository_map(files, repo_id="repo-det")
        map_2 = build_repository_map(list(reversed(files)), repo_id="repo-det")

        self.assertEqual(map_1["relationships"], map_2["relationships"])


if __name__ == "__main__":
    unittest.main()
