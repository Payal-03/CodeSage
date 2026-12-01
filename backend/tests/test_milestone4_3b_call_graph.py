"""
Unit tests for Milestone 4.3B: Cross-Module Call Graph Resolver.

Verifies:
- Same-module and module-level call resolution
- Cross-module `from module import name` and aliased imports
- `import pkg.submodule` vs `import pkg.submodule as alias` binding semantics
- Relative imports and package `__init__.py` re-exports
- Conservative `from package import name` when both export and submodule exist
- `self.method()` and `cls.method()` intra-class resolution and negative cases
- Lexical import scoping: nested function-local imports, class-method imports, no outer leakage
- Conservative external classification (stdlib/builtins/3rd-party vs missing local modules)
- Duplicate module names across source roots (`ambiguous`)
- No guessing on dynamic receivers, chained calls, or shadowed names
- Cross-repository isolation and deterministic output across repeated runs
"""

import unittest
from app.rag.call_graph import build_call_graph


class TestMilestone43BCallGraph(unittest.TestCase):

    def test_01_same_module_and_module_level_calls(self):
        files = [
            {
                "file_path": "app/service.py",
                "content": """
def helper():
    return 1

def run():
    return helper()

run()
""",
            }
        ]
        graph = build_call_graph(files, repo_id="repo-same-mod")
        edges = graph["edges"]

        run_to_helper = next(e for e in edges if e["caller_symbol"] == "run" and e["raw_callee"] == "helper")
        self.assertEqual(run_to_helper["status"], "resolved")
        self.assertEqual(run_to_helper["resolution_kind"], "same_module")
        self.assertEqual(run_to_helper["target_id"], "app/service.py:helper")

        mod_to_run = next(e for e in edges if e["caller_symbol"] == "<module>" and e["raw_callee"] == "run")
        self.assertEqual(mod_to_run["status"], "resolved")
        self.assertEqual(mod_to_run["target_id"], "app/service.py:run")

    def test_02_from_imports_and_aliases(self):
        files = [
            {
                "file_path": "backend/app/main.py",
                "content": """
from app.services.user import get_user as fetch_user
from app.services.user import create_user

def handler():
    u = fetch_user()
    return create_user(u)
""",
            },
            {
                "file_path": "backend/app/services/user.py",
                "content": """
def get_user():
    return {}

def create_user(u):
    return u
""",
            },
            {
                "file_path": "backend/app/__init__.py",
                "content": "",
            },
            {
                "file_path": "backend/app/services/__init__.py",
                "content": "",
            },
        ]
        graph = build_call_graph(files, repo_id="repo-from")
        edges = graph["edges"]

        fetch_edge = next(e for e in edges if e["raw_callee"] == "fetch_user")
        self.assertEqual(fetch_edge["status"], "resolved")
        self.assertEqual(fetch_edge["resolution_kind"], "from_import")
        self.assertEqual(fetch_edge["target_id"], "backend/app/services/user.py:get_user")

        create_edge = next(e for e in edges if e["raw_callee"] == "create_user")
        self.assertEqual(create_edge["status"], "resolved")
        self.assertEqual(create_edge["target_id"], "backend/app/services/user.py:create_user")

    def test_03_import_pkg_submodule_vs_alias(self):
        files = [
            {
                "file_path": "app/__init__.py",
                "content": "",
            },
            {
                "file_path": "app/services/__init__.py",
                "content": "",
            },
            {
                "file_path": "app/services/user.py",
                "content": """
def get_user():
    return "user"
""",
            },
            {
                "file_path": "app/entry_dotted.py",
                "content": """
import app.services.user

def run():
    return app.services.user.get_user()
""",
            },
            {
                "file_path": "app/entry_aliased.py",
                "content": """
import app.services.user as user_service

def run():
    return user_service.get_user()
""",
            },
        ]
        graph = build_call_graph(files, repo_id="repo-dotted")
        edges = graph["edges"]

        dotted_edge = next(
            e for e in edges
            if e["caller_file"] == "app/entry_dotted.py" and e["raw_callee"] == "app.services.user.get_user"
        )
        self.assertEqual(dotted_edge["status"], "resolved")
        self.assertEqual(dotted_edge["resolution_kind"], "module_import")
        self.assertEqual(dotted_edge["target_id"], "app/services/user.py:get_user")

        aliased_edge = next(
            e for e in edges
            if e["caller_file"] == "app/entry_aliased.py" and e["raw_callee"] == "user_service.get_user"
        )
        self.assertEqual(aliased_edge["status"], "resolved")
        self.assertEqual(aliased_edge["resolution_kind"], "module_import")
        self.assertEqual(aliased_edge["target_id"], "app/services/user.py:get_user")

    def test_04_relative_imports_and_package_init(self):
        files = [
            {
                "file_path": "pkg/__init__.py",
                "content": "from .core.utils import parse_data\n",
            },
            {
                "file_path": "pkg/core/__init__.py",
                "content": "",
            },
            {
                "file_path": "pkg/core/utils.py",
                "content": "def parse_data():\n    return {}\n",
            },
            {
                "file_path": "pkg/api/routes.py",
                "content": """
from ..core.utils import parse_data
from .helpers import format_out

def endpoint():
    d = parse_data()
    return format_out(d)
""",
            },
            {
                "file_path": "pkg/api/helpers.py",
                "content": "def format_out(x):\n    return x\n",
            },
            {
                "file_path": "pkg/consumer.py",
                "content": """
from pkg import parse_data

def consume():
    return parse_data()
""",
            },
        ]
        graph = build_call_graph(files, repo_id="repo-rel")
        edges = graph["edges"]

        rel_parent = next(
            e for e in edges
            if e["caller_file"] == "pkg/api/routes.py" and e["raw_callee"] == "parse_data"
        )
        self.assertEqual(rel_parent["status"], "resolved")
        self.assertEqual(rel_parent["resolution_kind"], "relative_import")
        self.assertEqual(rel_parent["target_id"], "pkg/core/utils.py:parse_data")

        rel_curr = next(
            e for e in edges
            if e["caller_file"] == "pkg/api/routes.py" and e["raw_callee"] == "format_out"
        )
        self.assertEqual(rel_curr["status"], "resolved")
        self.assertEqual(rel_curr["target_id"], "pkg/api/helpers.py:format_out")

        init_reexport = next(
            e for e in edges
            if e["caller_file"] == "pkg/consumer.py" and e["raw_callee"] == "parse_data"
        )
        self.assertEqual(init_reexport["status"], "resolved")
        self.assertEqual(init_reexport["resolution_kind"], "package_init")
        self.assertEqual(init_reexport["target_id"], "pkg/core/utils.py:parse_data")

    def test_05_from_package_import_name_ambiguous_when_both_export_and_submodule_exist(self):
        files = [
            {
                "file_path": "pkg/__init__.py",
                "content": "def helper():\n    return 'from_init'\n",
            },
            {
                "file_path": "pkg/helper.py",
                "content": "def run():\n    return 'from_submod'\n",
            },
            {
                "file_path": "main.py",
                "content": """
from pkg import helper

def test_call():
    helper()
""",
            },
        ]
        graph = build_call_graph(files, repo_id="repo-pkg-ambig")
        edge = next(e for e in graph["edges"] if e["raw_callee"] == "helper")
        self.assertEqual(edge["status"], "ambiguous")
        self.assertEqual(edge["resolution_kind"], "package_export_or_submodule")
        cand_ids = {c["target_id"] for c in edge["candidates"]}
        self.assertEqual(cand_ids, {"pkg/__init__.py:helper", "pkg/helper.py:<module>"})

    def test_06_self_and_cls_method_resolution(self):
        files = [
            {
                "file_path": "app/engine.py",
                "content": """
class Engine:
    @classmethod
    def build(cls):
        return cls._init_core()

    @classmethod
    def _init_core(cls):
        return cls()

    def run(self):
        self._step()
        self.inherited_or_missing()

    def _step(self):
        pass
""",
            }
        ]
        graph = build_call_graph(files, repo_id="repo-cls")
        edges = graph["edges"]

        cls_edge = next(e for e in edges if e["raw_callee"] == "cls._init_core")
        self.assertEqual(cls_edge["status"], "resolved")
        self.assertEqual(cls_edge["resolution_kind"], "intra_class")
        self.assertEqual(cls_edge["target_id"], "app/engine.py:Engine._init_core")

        self_edge = next(e for e in edges if e["raw_callee"] == "self._step")
        self.assertEqual(self_edge["status"], "resolved")
        self.assertEqual(self_edge["target_id"], "app/engine.py:Engine._step")

        missing_edge = next(e for e in edges if e["raw_callee"] == "self.inherited_or_missing")
        self.assertEqual(missing_edge["status"], "unresolved")
        self.assertEqual(missing_edge["resolution_kind"], "unresolved_method")

    def test_07_lexical_import_scoping_no_leakage(self):
        files = [
            {
                "file_path": "app/mod_a.py",
                "content": "def target():\n    return 'a'\n",
            },
            {
                "file_path": "app/mod_b.py",
                "content": "def target():\n    return 'b'\n",
            },
            {
                "file_path": "app/caller.py",
                "content": """
def outer():
    def inner():
        from app.mod_a import target
        target()
    target()

class Worker:
    def process(self):
        from app.mod_b import target
        target()
""",
            },
        ]
        graph = build_call_graph(files, repo_id="repo-scope")
        edges = graph["edges"]

        inner_edge = next(e for e in edges if e["caller_symbol"] == "outer.inner" and e["raw_callee"] == "target")
        self.assertEqual(inner_edge["status"], "resolved")
        self.assertEqual(inner_edge["target_id"], "app/mod_a.py:target")

        # Inner import MUST NOT leak into outer()
        outer_edge = next(e for e in edges if e["caller_symbol"] == "outer" and e["raw_callee"] == "target")
        self.assertEqual(outer_edge["status"], "unresolved")

        # Class method local import resolves within Worker.process
        method_edge = next(e for e in edges if e["caller_symbol"] == "Worker.process" and e["raw_callee"] == "target")
        self.assertEqual(method_edge["status"], "resolved")
        self.assertEqual(method_edge["target_id"], "app/mod_b.py:target")

    def test_08_conservative_external_vs_missing_local_module(self):
        files = [
            {
                "file_path": "app/__init__.py",
                "content": "",
            },
            {
                "file_path": "app/main.py",
                "content": """
import os
import requests
from app.missing_sub import ghost_fn
from nonexistent_custom_pkg import custom_fn

def run(items):
    os.path.join("a", "b")
    requests.get("https://example.com")
    len(items)
    ghost_fn()
    custom_fn()
""",
            },
        ]
        graph = build_call_graph(files, repo_id="repo-ext")
        edges = graph["edges"]

        os_edge = next(e for e in edges if e["raw_callee"] == "os.path.join")
        self.assertEqual(os_edge["status"], "external")

        req_edge = next(e for e in edges if e["raw_callee"] == "requests.get")
        self.assertEqual(req_edge["status"], "external")

        len_edge = next(e for e in edges if e["raw_callee"] == "len")
        self.assertEqual(len_edge["status"], "external")
        self.assertEqual(len_edge["resolution_kind"], "builtin")

        # Missing local module must NOT be classified as external
        ghost_edge = next(e for e in edges if e["raw_callee"] == "ghost_fn")
        self.assertEqual(ghost_edge["status"], "unresolved")

        # Unknown unconfirmed package must NOT be blindly classified as external
        custom_edge = next(e for e in edges if e["raw_callee"] == "custom_fn")
        self.assertEqual(custom_edge["status"], "unresolved")

    def test_09_no_guessing_on_dynamic_or_shadowed_calls(self):
        files = [
            {
                "file_path": "app/other.py",
                "content": "def helper():\n    pass\n",
            },
            {
                "file_path": "app/main.py",
                "content": """
def helper():
    pass

def run(helper, obj):
    helper()
    obj.save()
    get_service().helper()
""",
            },
        ]
        graph = build_call_graph(files, repo_id="repo-noguess")
        edges = graph["edges"]

        param_shadow = next(e for e in edges if e["caller_symbol"] == "run" and e["raw_callee"] == "helper")
        self.assertEqual(param_shadow["status"], "unresolved")
        self.assertEqual(param_shadow["resolution_kind"], "shadowed")

        obj_edge = next(e for e in edges if e["raw_callee"] == "obj.save")
        self.assertEqual(obj_edge["status"], "unresolved")

        chained_edge = next(e for e in edges if e["raw_callee"] == "get_service().helper")
        self.assertEqual(chained_edge["status"], "unresolved")
        self.assertEqual(chained_edge["resolution_kind"], "dynamic_or_complex")

    def test_10_duplicate_module_names_across_source_roots_ambiguous(self):
        files = [
            {"file_path": "svc_a/app/__init__.py", "content": ""},
            {"file_path": "svc_a/app/utils.py", "content": "def clean():\n    return 1\n"},
            {"file_path": "svc_b/app/__init__.py", "content": ""},
            {"file_path": "svc_b/app/utils.py", "content": "def clean():\n    return 2\n"},
            {
                "file_path": "runner.py",
                "content": """
from app.utils import clean

def main():
    clean()
""",
            },
        ]
        graph = build_call_graph(files, repo_id="repo-dup-roots")
        edge = next(e for e in graph["edges"] if e["raw_callee"] == "clean")
        self.assertEqual(edge["status"], "ambiguous")
        self.assertEqual(edge["resolution_kind"], "duplicate_source_root")
        cand_ids = {c["target_id"] for c in edge["candidates"]}
        self.assertEqual(cand_ids, {"svc_a/app/utils.py:clean", "svc_b/app/utils.py:clean"})

    def test_11_cross_repository_isolation_and_determinism(self):
        repo_a_files = [
            {"file_path": "mod.py", "content": "def shared():\n    return 'a'\n"},
            {"file_path": "main.py", "content": "from mod import shared\ndef run():\n    shared()\n"},
        ]
        repo_b_files = [
            {"file_path": "other.py", "content": "def only_b():\n    return 'b'\n"},
            {"file_path": "main.py", "content": "from mod import shared\ndef run():\n    shared()\n"},
        ]

        graph_a = build_call_graph(repo_a_files, repo_id="https://github.com/org/repo-a")
        graph_b = build_call_graph(repo_b_files, repo_id="https://github.com/org/repo-b")

        self.assertEqual(graph_a["repo_id"], "https://github.com/org/repo-a")
        self.assertEqual(graph_b["repo_id"], "https://github.com/org/repo-b")

        edge_a = next(e for e in graph_a["edges"] if e["raw_callee"] == "shared")
        self.assertEqual(edge_a["status"], "resolved")
        self.assertEqual(edge_a["target_id"], "mod.py:shared")

        edge_b = next(e for e in graph_b["edges"] if e["raw_callee"] == "shared")
        self.assertEqual(edge_b["status"], "unresolved")

        # Determinism regardless of input file order
        graph_a_reversed = build_call_graph(list(reversed(repo_a_files)), repo_id="https://github.com/org/repo-a")
        self.assertEqual(graph_a, graph_a_reversed)

    def test_12_enclosing_function_import_visibility_and_inner_shadowing(self):
        # Case A: Enclosing import visible to nested function
        files_a = [
            {"file_path": "mod_b.py", "content": "def fn():\n    pass\n"},
            {
                "file_path": "caller.py",
                "content": """
def outer():
    from mod_b import fn
    def inner():
        fn()
""",
            },
        ]
        graph_a = build_call_graph(files_a, repo_id="repo-case-a")
        edge_a = next(e for e in graph_a["edges"] if e["caller_symbol"] == "outer.inner" and e["raw_callee"] == "fn")
        self.assertEqual(edge_a["status"], "resolved")
        self.assertEqual(edge_a["resolution_kind"], "from_import")
        self.assertEqual(edge_a["target_id"], "mod_b.py:fn")

        # Case B: Inner parameter shadows enclosing import
        files_b = [
            {"file_path": "mod_b.py", "content": "def fn():\n    pass\n"},
            {
                "file_path": "caller.py",
                "content": """
def outer():
    from mod_b import fn
    def inner(fn):
        fn()
""",
            },
        ]
        graph_b = build_call_graph(files_b, repo_id="repo-case-b")
        edge_b = next(e for e in graph_b["edges"] if e["caller_symbol"] == "outer.inner" and e["raw_callee"] == "fn")
        self.assertEqual(edge_b["status"], "unresolved")
        self.assertEqual(edge_b["resolution_kind"], "shadowed")

        # Case C: Inner local assignment shadows enclosing import
        files_c = [
            {"file_path": "mod_b.py", "content": "def fn():\n    pass\n"},
            {
                "file_path": "caller.py",
                "content": """
def outer():
    from mod_b import fn
    def inner():
        fn = lambda: None
        fn()
""",
            },
        ]
        graph_c = build_call_graph(files_c, repo_id="repo-case-c")
        edge_c = next(e for e in graph_c["edges"] if e["caller_symbol"] == "outer.inner" and e["raw_callee"] == "fn")
        self.assertEqual(edge_c["status"], "unresolved")
        self.assertEqual(edge_c["resolution_kind"], "shadowed")

        # Case D: Inner import does not leak into outer
        files_d = [
            {"file_path": "mod_b.py", "content": "def fn():\n    pass\n"},
            {
                "file_path": "caller.py",
                "content": """
def outer():
    def inner():
        from mod_b import fn
    fn()
""",
            },
        ]
        graph_d = build_call_graph(files_d, repo_id="repo-case-d")
        edge_d = next(e for e in graph_d["edges"] if e["caller_symbol"] == "outer" and e["raw_callee"] == "fn")
        self.assertEqual(edge_d["status"], "unresolved")


if __name__ == "__main__":
    unittest.main()
