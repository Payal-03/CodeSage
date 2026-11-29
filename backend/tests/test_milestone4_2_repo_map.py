"""
Unit tests for Milestone 4.2A: Deterministic Repository Map Builder.

Validates:
1. Map generation from representative Python and non-Python files.
2. Directory/module grouping.
3. Test-file identification.
4. Symbol extraction into primary symbols.
5. Docstring-based summaries.
6. Framework-pattern summaries only when supported by content.
7. Generic fallback for unsupported file types.
8. Deterministic output.
9. Empty input and missing metadata.
10. Compact output budget and omission indication.
11. Preservation of all files in the full map.
"""

import unittest
from app.rag.repo_map import (
    build_repository_map,
    generate_compact_file_map_text,
    generate_file_summary,
    extract_module_docstring,
    extract_primary_symbols,
)


class TestMilestone42RepoMap(unittest.TestCase):

    def test_01_map_generation_representative_files(self):
        files = [
            {
                "file_path": "backend/app/main.py",
                "extension": ".py",
                "content": '"""FastAPI application entry point."""\napp = FastAPI()',
                "total_lines": 2,
                "language": "python",
                "symbols": [{"type": "function", "name": "health"}]
            },
            {
                "file_path": "README.md",
                "extension": ".md",
                "content": "# CodeSage Documentation\nLocal code assistant.",
                "total_lines": 2,
                "language": "markdown",
                "symbols": []
            },
            {
                "file_path": "config/settings.json",
                "extension": ".json",
                "content": '{"port": 8000}',
                "total_lines": 1,
                "language": "json",
                "symbols": []
            }
        ]

        repo_map = build_repository_map(files, repo_id="codesage-test")

        self.assertEqual(repo_map["repo_id"], "codesage-test")
        self.assertEqual(repo_map["total_files"], 3)
        self.assertEqual(set(repo_map["root_components"]), {".", "backend", "config"})
        self.assertEqual(len(repo_map["files"]), 3)

        for f in repo_map["files"]:
            self.assertIn("file_path", f)
            self.assertIn("is_test", f)
            self.assertIn("extension", f)
            self.assertIn("summary", f)
            self.assertIn("primary_symbols", f)

    def test_02_directory_module_grouping(self):
        files = [
            {"file_path": "backend/app/rag/qa.py", "content": "def answer(): pass", "extension": ".py"},
            {"file_path": "backend/app/rag/chunker.py", "content": "def chunk(): pass", "extension": ".py"},
            {"file_path": "frontend/streamlit_app.py", "content": "st.title('App')", "extension": ".py"},
            {"file_path": "docs/architecture.md", "content": "# Architecture", "extension": ".md"},
            {"file_path": "README.md", "content": "# Readme", "extension": ".md"},
        ]

        repo_map = build_repository_map(files)
        modules = repo_map["modules"]

        self.assertIn("backend/app/rag", modules)
        self.assertIn("frontend", modules)
        self.assertIn("docs", modules)
        self.assertIn(".", modules)

        rag_files = [f["file_path"] for f in modules["backend/app/rag"]]
        self.assertIn("backend/app/rag/qa.py", rag_files)
        self.assertIn("backend/app/rag/chunker.py", rag_files)

    def test_03_test_file_identification(self):
        files = [
            {"file_path": "backend/tests/test_qa.py", "content": "def test_qa(): pass", "extension": ".py"},
            {"file_path": "tests/test_api.py", "content": "def test_api(): pass", "extension": ".py"},
            {"file_path": "unit_test.py", "content": "def test_unit(): pass", "extension": ".py"},
            {"file_path": "backend/app/main.py", "content": "def main(): pass", "extension": ".py"},
            {"file_path": "frontend/streamlit_app.py", "content": "import streamlit as st", "extension": ".py"},
        ]

        repo_map = build_repository_map(files)
        file_lookup = {f["file_path"]: f["is_test"] for f in repo_map["files"]}

        self.assertTrue(file_lookup["backend/tests/test_qa.py"])
        self.assertTrue(file_lookup["tests/test_api.py"])
        self.assertTrue(file_lookup["unit_test.py"])
        self.assertFalse(file_lookup["backend/app/main.py"])
        self.assertFalse(file_lookup["frontend/streamlit_app.py"])

    def test_04_symbol_extraction_primary_symbols(self):
        symbols = [
            {"type": "class", "name": "VectorIndex"},
            {"type": "function", "name": "search_similar"},
            {"type": "async_function", "name": "async_query"},
            {"type": "method", "name": "VectorIndex.add_documents"},
            {"type": "variable", "name": "DEFAULT_THRESHOLD"},
            {"type": "import", "name": "os"},
        ]

        primary = extract_primary_symbols(symbols)

        self.assertIn("VectorIndex", primary)
        self.assertIn("search_similar", primary)
        self.assertIn("async_query", primary)
        self.assertIn("VectorIndex.add_documents", primary)
        self.assertNotIn("DEFAULT_THRESHOLD", primary)
        self.assertNotIn("os", primary)

    def test_05_docstring_based_summaries(self):
        content_multiline = '''"""
        High-performance embedding cache and index manager.

        This module manages in-memory caching.
        """
def get_cache(): pass
'''
        content_single = '"""Ollama client communication wrapper."""\nimport requests'

        summary_multi = generate_file_summary({"file_path": "cache.py", "content": content_multiline, "extension": ".py"})
        summary_single = generate_file_summary({"file_path": "client.py", "content": content_single, "extension": ".py"})

        self.assertEqual(summary_multi, "High-performance embedding cache and index manager.")
        self.assertEqual(summary_single, "Ollama client communication wrapper.")

    def test_06_framework_pattern_summaries_only_when_grounded(self):
        # Streamlit content pattern
        st_file = {
            "file_path": "ui.py",
            "extension": ".py",
            "content": "import streamlit as st\nst.title('CodeSage')",
            "symbols": []
        }
        summary_st = generate_file_summary(st_file)
        self.assertIn("Streamlit", summary_st)

        # FastAPI content pattern
        api_file = {
            "file_path": "routes.py",
            "extension": ".py",
            "content": "from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/ping')\ndef ping(): pass",
            "symbols": []
        }
        summary_api = generate_file_summary(api_file)
        self.assertIn("FastAPI", summary_api)

        # Generic code should NOT falsely claim FastAPI or Streamlit
        generic_file = {
            "file_path": "math_utils.py",
            "extension": ".py",
            "content": "a = 1\nb = 2\nc = a + b",
            "symbols": []
        }
        summary_generic = generate_file_summary(generic_file)
        self.assertNotIn("FastAPI", summary_generic)
        self.assertNotIn("Streamlit", summary_generic)
        self.assertEqual(summary_generic, "Python source file")

    def test_07_generic_fallback_for_unsupported_file_types(self):
        cases = [
            ("requirements.txt", "fastapi\nuvicorn", ".txt", "Python package dependencies"),
            ("README.md", "# Project", ".md", "Project documentation and overview"),
            ("config.yaml", "port: 8080", ".yaml", "YAML configuration file"),
            ("unknown.customext", "custom binary or text", ".customext", "CUSTOMEXT source file"),
        ]

        for fname, content, ext, expected in cases:
            summary = generate_file_summary({"file_path": fname, "content": content, "extension": ext, "symbols": []})
            self.assertEqual(summary, expected)

    def test_08_deterministic_output(self):
        files = [
            {"file_path": "b.py", "content": "def b(): pass", "symbols": [{"type": "function", "name": "b"}]},
            {"file_path": "a.py", "content": "def a(): pass", "symbols": [{"type": "function", "name": "a"}]},
            {"file_path": "c/d.py", "content": "def d(): pass", "symbols": [{"type": "function", "name": "d"}]},
        ]

        map_1 = build_repository_map(files, repo_id="det-test")
        map_2 = build_repository_map(files, repo_id="det-test")

        self.assertEqual(map_1, map_2)
        # Ensure root components and modules are consistently sorted
        self.assertEqual(map_1["root_components"], sorted(map_1["root_components"]))
        self.assertEqual(list(map_1["modules"].keys()), sorted(list(map_1["modules"].keys())))

    def test_09_empty_input_and_missing_metadata(self):
        # Empty input list
        empty_map = build_repository_map([])
        self.assertEqual(empty_map["total_files"], 0)
        self.assertEqual(empty_map["root_components"], [])
        self.assertEqual(empty_map["modules"], {})
        self.assertEqual(empty_map["files"], [])

        # Missing metadata fields
        incomplete_file = {"file_path": "missing_meta.py"}
        res = build_repository_map([incomplete_file])
        self.assertEqual(res["total_files"], 1)
        self.assertEqual(res["files"][0]["extension"], ".py")
        self.assertEqual(res["files"][0]["summary"], "Empty python source file")
        self.assertEqual(res["files"][0]["primary_symbols"], [])

        # Non-dict file input
        res_invalid = build_repository_map([None, "not_a_dict"])
        self.assertEqual(res_invalid["total_files"], 0)

    def test_10_compact_output_budget_and_omission_indication(self):
        files = []
        # Create 15 production files and 5 test files
        for i in range(15):
            files.append({
                "file_path": f"backend/app/service_{i}.py",
                "extension": ".py",
                "content": f'"""Service {i} implementation."""\ndef run_{i}(): pass',
                "symbols": [{"type": "function", "name": f"run_{i}"}]
            })
        for i in range(5):
            files.append({
                "file_path": f"backend/tests/test_service_{i}.py",
                "extension": ".py",
                "content": f'def test_run_{i}(): pass',
                "symbols": [{"type": "function", "name": f"test_run_{i}"}]
            })

        repo_map = build_repository_map(files)

        # Compact outline with small token budget (e.g. 70 tokens)
        compact_text = generate_compact_file_map_text(repo_map, max_tokens=70)

        # Verify omission text is present
        self.assertIn("omitted due to token budget", compact_text)
        # Verify production module appears before test module
        self.assertIn("backend/app/", compact_text)
        # Verify it doesn't crash on empty
        empty_compact = generate_compact_file_map_text({})
        self.assertIn("empty", empty_compact.lower())

    def test_11_preservation_of_all_files_in_full_map(self):
        files = [
            {"file_path": f"src/module_{i}.py", "content": f"x = {i}", "extension": ".py"}
            for i in range(25)
        ]

        repo_map = build_repository_map(files)
        self.assertEqual(len(repo_map["files"]), 25)

        # Generate compact text with small budget that forces omission
        compact_text = generate_compact_file_map_text(repo_map, max_tokens=50)
        self.assertIn("omitted due to token budget", compact_text)

        # Verify the underlying repo_map is completely untouched and still retains all 25 files
        self.assertEqual(repo_map["total_files"], 25)
        self.assertEqual(len(repo_map["files"]), 25)
        self.assertEqual(len(repo_map["modules"]["src"]), 25)

    def test_12_frontend_and_directory_test_classification(self):
        files = [
            {"file_path": "frontend/src/Button.test.tsx", "content": "test()"},
            {"file_path": "frontend/src/App.spec.ts", "content": "describe()"},
            {"file_path": "frontend/src/__tests__/utils.js", "content": "assert()"},
            {"file_path": "frontend/src/index.tsx", "content": "render()"},
        ]
        repo_map = build_repository_map(files)
        lookup = {f["file_path"]: f["is_test"] for f in repo_map["files"]}

        self.assertTrue(lookup["frontend/src/Button.test.tsx"])
        self.assertTrue(lookup["frontend/src/App.spec.ts"])
        self.assertTrue(lookup["frontend/src/__tests__/utils.js"])
        self.assertFalse(lookup["frontend/src/index.tsx"])

    def test_13_production_test_utility_exclusion(self):
        files = [
            {"file_path": "backend/app/test_runner.py", "content": "def run(): pass"},
            {"file_path": "backend/app/test_utils.py", "content": "def helper(): pass"},
            {"file_path": "test_runner.py", "content": "def main(): pass"},
            {"file_path": "backend/tests/test_runner.py", "content": "def test_run(): pass"},
        ]
        repo_map = build_repository_map(files)
        lookup = {f["file_path"]: f["is_test"] for f in repo_map["files"]}

        # Outside test directories, test_runner and test_utils are production files
        self.assertFalse(lookup["backend/app/test_runner.py"])
        self.assertFalse(lookup["backend/app/test_utils.py"])
        self.assertFalse(lookup["test_runner.py"])
        # Inside tests/ directory, it is a test file
        self.assertTrue(lookup["backend/tests/test_runner.py"])

    def test_14_tiny_and_varying_token_budgets(self):
        files = [
            {"file_path": f"service_{i}.py", "content": f'"""Service {i}"""\ndef f{i}(): pass', "extension": ".py", "symbols": [{"type": "function", "name": f"f{i}"}]}
            for i in range(10)
        ]
        repo_map = build_repository_map(files)

        # Micro budgets (< 20): minimal truncation indicator, no bloated outline headers
        for tiny_budget in [1, 5, 10]:
            out = generate_compact_file_map_text(repo_map, max_tokens=tiny_budget)
            self.assertTrue(out.startswith("... ["))
            self.assertIn("omitted due to token budget", out)
            self.assertNotIn("Repository Structure:", out)

        # Budget 20: tight budget handled cleanly
        out_20 = generate_compact_file_map_text(repo_map, max_tokens=20)
        self.assertIn("omitted due to token budget", out_20)

        # Budget 60: compact outline with header and omission indicator
        out_60 = generate_compact_file_map_text(repo_map, max_tokens=60)
        self.assertIn("Repository Structure:", out_60)
        self.assertIn("omitted due to token budget", out_60)

        # Budget 250: roomy budget contains structured entries
        out_250 = generate_compact_file_map_text(repo_map, max_tokens=250)
        self.assertIn("Repository Structure:", out_250)
        self.assertIn("service_0.py", out_250)

    def test_15_docstring_boilerplate_sanitization_and_preservation(self):
        # Case A: Copyright / License only -> should fall back to extracted symbol
        content_copyright_only = '''"""
        Copyright (c) 2024 Acme Corp. All rights reserved.
        Licensed under the Apache License, Version 2.0.
        """
class DatabasePool:
    pass
'''
        file_a = {
            "file_path": "db.py",
            "extension": ".py",
            "content": content_copyright_only,
            "symbols": [{"type": "class", "name": "DatabasePool"}]
        }
        summary_a = generate_file_summary(file_a)
        self.assertNotIn("Copyright", summary_a)
        self.assertEqual(summary_a, "Defines class(es) DatabasePool")

        # Case B: Boilerplate header followed by genuine description -> preserves description
        content_author_and_desc = '''"""
        Copyright 2024 CodeSage.
        Author: Jane Doe
        Date: 2024-05-01

        High-performance embedding and vector indexing service.
        """
'''
        file_b = {"file_path": "index.py", "extension": ".py", "content": content_author_and_desc, "symbols": []}
        summary_b = generate_file_summary(file_b)
        self.assertNotIn("Copyright", summary_b)
        self.assertNotIn("Author", summary_b)
        self.assertEqual(summary_b, "High-performance embedding and vector indexing service.")

        # Case C: Clean single-line descriptive docstring preserved intact
        content_clean = '"""FastAPI application entry point."""\napp = FastAPI()'
        file_c = {"file_path": "main.py", "extension": ".py", "content": content_clean, "symbols": []}
        summary_c = generate_file_summary(file_c)
        self.assertEqual(summary_c, "FastAPI application entry point.")

    def test_16_windows_backslash_normalization_and_deduplication(self):
        files = [
            {"file_path": "backend\\app\\main.py", "content": "app = FastAPI()", "extension": ".py"},
            {"file_path": "backend/app/main.py", "content": "app = FastAPI()", "extension": ".py"},  # Duplicate
            {"file_path": "frontend\\streamlit_app.py", "content": "st.title()", "extension": ".py"},
            {"file_path": "frontend/streamlit_app.py", "content": "st.title()", "extension": ".py"},  # Duplicate
        ]
        repo_map = build_repository_map(files)

        # Deduplication must reduce 4 entries to 2 distinct files
        self.assertEqual(repo_map["total_files"], 2)
        self.assertEqual(len(repo_map["files"]), 2)

        file_paths = [f["file_path"] for f in repo_map["files"]]
        self.assertIn("backend/app/main.py", file_paths)
        self.assertIn("frontend/streamlit_app.py", file_paths)
        self.assertNotIn("backend\\app\\main.py", file_paths)

        # Module file counts must also reflect deduplicated counts
        self.assertEqual(len(repo_map["modules"]["backend/app"]), 1)
        self.assertEqual(len(repo_map["modules"]["frontend"]), 1)


if __name__ == "__main__":
    unittest.main()
