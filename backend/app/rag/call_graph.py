"""
Cross-module static call graph resolver for Python repositories (Milestone 4.3B).

Builds a deterministic, repository-scoped call graph from scanned Python files
using Tree-sitter call/import extraction (`call_extractor.py`) and AST symbol
definitions (`code_parser.py`).

Key design principles:
- Strictly static and deterministic (no LLM inference, no runtime type guessing).
- Lexical scope accurate (module, function, nested function, class, method).
- Conservative external classification (requires positive stdlib/builtin/3rd-party evidence).
- Explicit ambiguity reporting (never guesses across duplicate source roots or dual package exports).
- Repository-isolated (every node and edge is scoped to a single `repo_id`).
"""

import builtins
import importlib.metadata
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Set, Tuple

from app.ingestion.call_extractor import extract_calls_and_imports
from app.ingestion.code_parser import parse_python_code

DOTTED_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")

BUILTIN_NAMES: Set[str] = set(dir(builtins))

STDLIB_MODULES: Set[str] = set(getattr(sys, "stdlib_module_names", set())) | set(sys.builtin_module_names)

COMMON_THIRD_PARTY_PACKAGES: Set[str] = {
    "aiohttp", "alembic", "anthropic", "boto3", "botocore", "bs4", "celery",
    "chromadb", "click", "cv2", "django", "dotenv", "fastapi", "flask",
    "git", "gitpython", "google", "httpx", "jinja2", "langchain", "lxml",
    "matplotlib", "numpy", "openai", "pandas", "PIL", "psutil", "psycopg2",
    "pydantic", "pymongo", "pytest", "yaml", "pyyaml", "rank_bm25", "redis",
    "requests", "rich", "scipy", "seaborn", "sentence_transformers", "sklearn",
    "sqlalchemy", "starlette", "streamlit", "tensorflow", "torch", "tqdm",
    "tree_sitter", "tree_sitter_language_pack", "typer", "urllib3", "uvicorn",
}


def _discover_installed_packages() -> Set[str]:
    """Collect top-level importable package names from the active Python environment."""
    pkgs = set(COMMON_THIRD_PARTY_PACKAGES)
    try:
        dist_map = importlib.metadata.packages_distributions()
        pkgs.update(dist_map.keys())
    except Exception:
        pass
    return pkgs


KNOWN_THIRD_PARTY_PACKAGES: Set[str] = _discover_installed_packages()


def _normalize_posix_path(file_path: str) -> str:
    """Normalize any file path to a clean POSIX relative path."""
    return Path(str(file_path).replace("\\", "/")).as_posix().lstrip("./")


def _make_node_id(file_path: str, symbol_name: str) -> str:
    return f"{file_path}:{symbol_name}"


def _is_known_external_module(module_name: str, repo_top_packages: Set[str]) -> bool:
    """
    Conservative check for whether a missing module is positively known to be external
    (Python stdlib or installed/known third-party package).
    Never classifies a known repository package prefix as external.
    """
    if not module_name:
        return False
    top_pkg = module_name.split(".")[0]
    if top_pkg in repo_top_packages:
        return False
    return top_pkg in STDLIB_MODULES or top_pkg in KNOWN_THIRD_PARTY_PACKAGES


def _compute_source_roots(py_paths: List[str]) -> List[str]:
    """
    Detect Python source roots in the repository:
    - "" (repository root) is always included.
    - Any parent directory of a top-level package (a dir with __init__.py whose parent lacks __init__.py)
      is also included (e.g., 'backend' if 'backend/app/__init__.py' exists).
    """
    init_dirs = {
        PurePosixPath(p).parent.as_posix()
        for p in py_paths
        if PurePosixPath(p).name == "__init__.py"
    }

    roots: Set[str] = {""}
    for d in init_dirs:
        if d in ("", "."):
            continue
        parent = PurePosixPath(d).parent.as_posix()
        if parent not in init_dirs:
            roots.add("" if parent == "." else parent)

    return sorted(roots)


def _file_to_module_name(rel_posix_path: str) -> str:
    """Convert a relative POSIX .py path to a Python dotted module name."""
    if rel_posix_path == "__init__.py":
        return ""
    if rel_posix_path.endswith("/__init__.py"):
        return rel_posix_path[:-len("/__init__.py")].replace("/", ".")
    if rel_posix_path.endswith(".py"):
        return rel_posix_path[:-3].replace("/", ".")
    return rel_posix_path.replace("/", ".")


def _resolve_relative_base(caller_file: str, level: int, module: str) -> Optional[str]:
    """
    Compute the absolute dotted module name (relative to repo or source root? Wait:
    relative to caller_file's directory!) -> returns a POSIX module stem path (without .py)
    or None if relative level escapes the repository root.
    """
    caller_dir = PurePosixPath(caller_file).parent
    dir_parts = [] if str(caller_dir) in ("", ".") else list(caller_dir.parts)

    up_count = level - 1
    if up_count > len(dir_parts):
        return None

    base_parts = dir_parts[:len(dir_parts) - up_count]
    if module:
        base_parts.extend(module.split("."))
    return "/".join(base_parts)


def _get_lexical_scope_chain(
    caller: str,
    caller_type: str,
    file_symbols: Dict[str, Dict[str, Any]],
) -> List[Tuple[str, str]]:
    """
    Return the ordered LEGB scope lookup chain [(scope_name, scope_type), ...]
    from innermost to outermost for a call site.

    Follows Python's LEGB rule: enclosing class scopes are skipped for methods/nested
    functions inside the class, while direct class-body calls see their own class scope.
    """
    if caller_type == "module" or caller == "<module>":
        return [("<module>", "module")]

    chain: List[Tuple[str, str]] = [(caller, caller_type)]
    parts = caller.split(".")

    for i in range(len(parts) - 1, 0, -1):
        prefix = ".".join(parts[:i])
        sym_info = file_symbols.get(prefix)
        # Skip enclosing class scopes when looking up from inside a method/inner function
        if sym_info and sym_info.get("type") == "class":
            continue
        # Also skip if prefix is a class name without full symbol match (nested class heuristic)
        if i == 1 and caller_type in ("method", "async_method") and parts[0] in file_symbols and file_symbols[parts[0]].get("type") == "class":
            continue
        chain.append((prefix, "function"))

    chain.append(("<module>", "module"))
    return chain


def build_call_graph(files: List[Dict[str, Any]], repo_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Build a deterministic cross-module call graph for a repository's scanned files.

    Args:
        files: List of file dicts from `scan_repository()` (with `file_path`, `content`,
               optional `extension`, and optional `symbols`).
        repo_id: Repository identifier to attach for strict repository isolation.

    Returns:
        Structured call graph dictionary with `repo_id`, `nodes`, `edges`, and `stats`.
    """
    # 1. Normalize and deduplicate Python files deterministically
    py_files: Dict[str, Dict[str, Any]] = {}
    for f in files or []:
        if not isinstance(f, dict):
            continue
        raw_path = f.get("file_path") or ""
        if not raw_path:
            continue
        norm_path = _normalize_posix_path(raw_path)
        ext = (f.get("extension") or PurePosixPath(norm_path).suffix).lower()
        if ext != ".py":
            continue
        if norm_path not in py_files:
            py_files[norm_path] = {
                "file_path": norm_path,
                "content": f.get("content", "") or "",
                "symbols": f.get("symbols") or [],
            }

    sorted_py_paths = sorted(py_files.keys())
    source_roots = _compute_source_roots(sorted_py_paths)

    # 2. Index modules, symbols, imports, and calls
    module_to_files: Dict[str, List[str]] = {}
    posix_stem_to_files: Dict[str, List[str]] = {}
    repo_top_packages: Set[str] = set()

    file_symbols: Dict[str, Dict[str, Dict[str, Any]]] = {}
    file_imports: Dict[str, List[Dict[str, Any]]] = {}
    file_calls: Dict[str, List[Dict[str, Any]]] = {}

    nodes: Dict[str, Dict[str, Any]] = {}

    for norm_path in sorted_py_paths:
        # Stem indexing for exact relative path lookup
        if norm_path.endswith("/__init__.py"):
            stem = norm_path[:-len("/__init__.py")]
        elif norm_path == "__init__.py":
            stem = ""
        else:
            stem = norm_path[:-3]
        posix_stem_to_files.setdefault(stem, []).append(norm_path)

        # Module name indexing across all detected source roots
        for root in source_roots:
            if root == "":
                rel = norm_path
            elif norm_path.startswith(root + "/"):
                rel = norm_path[len(root) + 1:]
            else:
                continue

            mod_name = _file_to_module_name(rel)
            if mod_name:
                lst = module_to_files.setdefault(mod_name, [])
                if norm_path not in lst:
                    lst.append(norm_path)
                repo_top_packages.add(mod_name.split(".")[0])

        # Parse symbols if not already provided
        content = py_files[norm_path]["content"]
        symbols = py_files[norm_path]["symbols"]
        if not symbols and content.strip():
            symbols = parse_python_code(content)

        sym_map: Dict[str, Dict[str, Any]] = {}
        for sym in symbols:
            s_type = sym.get("type")
            s_name = sym.get("name")
            if s_type in ("function", "class", "method") and s_name:
                sym_map[s_name] = {
                    "type": s_type,
                    "start_line": sym.get("start_line", 1),
                    "end_line": sym.get("end_line", 1),
                }
                nid = _make_node_id(norm_path, s_name)
                nodes[nid] = {
                    "id": nid,
                    "file_path": norm_path,
                    "symbol_name": s_name,
                    "symbol_type": s_type,
                    "start_line": sym.get("start_line", 1),
                    "end_line": sym.get("end_line", 1),
                }

        file_symbols[norm_path] = sym_map

        # Extract calls and scoped imports
        extracted = extract_calls_and_imports(content, file_path=norm_path)
        file_imports[norm_path] = extracted.get("imports", [])
        file_calls[norm_path] = extracted.get("calls", [])

    # Sort candidate file lists for determinism
    for k in module_to_files:
        module_to_files[k].sort()
    for k in posix_stem_to_files:
        posix_stem_to_files[k].sort()

    # 3. Build scoped import tables per file
    # scoped_bindings[file_path][scope_name][local_name] -> list of binding dicts (in order)
    scoped_bindings: Dict[str, Dict[str, Dict[str, List[Dict[str, Any]]]]] = {}
    scoped_wildcards: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}

    for norm_path in sorted_py_paths:
        bindings_by_scope: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        wildcards_by_scope: Dict[str, List[Dict[str, Any]]] = {}

        for imp in file_imports[norm_path]:
            scope_name = imp.get("scope", "<module>")
            imp_type = imp.get("import_type")
            mod = imp.get("module", "")
            name = imp.get("name", "")
            alias = imp.get("alias")
            level = imp.get("level", 0)
            is_wildcard = imp.get("is_wildcard", False)

            if is_wildcard:
                wildcards_by_scope.setdefault(scope_name, []).append(imp)
                continue

            scope_map = bindings_by_scope.setdefault(scope_name, {})

            if imp_type == "standard":
                if alias:
                    local_name = alias
                    scope_map.setdefault(local_name, []).append({
                        "kind": "module_alias",
                        "module": mod,
                        "level": 0,
                        "raw": imp.get("raw_statement", ""),
                    })
                else:
                    local_name = mod.split(".")[0] if mod else ""
                    if local_name:
                        scope_map.setdefault(local_name, []).append({
                            "kind": "module_root",
                            "module": mod,
                            "level": 0,
                            "raw": imp.get("raw_statement", ""),
                        })
            elif imp_type == "from":
                local_name = alias if alias else name
                if local_name:
                    scope_map.setdefault(local_name, []).append({
                        "kind": "from_symbol",
                        "module": mod,
                        "orig_name": name,
                        "level": level,
                        "raw": imp.get("raw_statement", ""),
                    })

        scoped_bindings[norm_path] = bindings_by_scope
        scoped_wildcards[norm_path] = wildcards_by_scope

    def _find_binding(norm_path: str, scope_chain: List[Tuple[str, str]], ident: str) -> Optional[List[Dict[str, Any]]]:
        """Look up `ident` in the file's scoped import tables following LEGB scope chain."""
        file_scopes = scoped_bindings.get(norm_path, {})
        for s_name, _ in scope_chain:
            if s_name in file_scopes and ident in file_scopes[s_name]:
                return file_scopes[s_name][ident]
        return None

    def _find_wildcards(norm_path: str, scope_chain: List[Tuple[str, str]]) -> List[Dict[str, Any]]:
        file_wc = scoped_wildcards.get(norm_path, {})
        found = []
        for s_name, _ in scope_chain:
            if s_name in file_wc:
                found.extend(file_wc[s_name])
        return found

    def _resolve_module_files(caller_file: str, level: int, mod_name: str) -> Tuple[List[str], Optional[str]]:
        """
        Return (matching_repo_files, error_reason).
        For relative imports (level >= 1), resolves strictly relative to `caller_file`.
        For absolute imports (level == 0), resolves against `module_to_files`.
        """
        if level >= 1:
            stem = _resolve_relative_base(caller_file, level, mod_name)
            if stem is None:
                return [], f"Relative import (level={level}) exceeds repository root from '{caller_file}'"
            return posix_stem_to_files.get(stem, []), None
        return module_to_files.get(mod_name, []), None

    def _resolve_package_init_reexport(
        init_file: str,
        sym_name: str,
        visited: Optional[Set[Tuple[str, str]]] = None,
    ) -> Tuple[List[Tuple[str, str]], Optional[str]]:
        """
        Resolve an explicit static export or re-export inside a package __init__.py.
        Returns ([(target_file, target_symbol), ...], reason_note).
        """
        if visited is None:
            visited = set()
        state = (init_file, sym_name)
        if state in visited:
            return [], "Cyclic re-export in __init__.py"
        visited.add(state)

        # Direct definition in __init__.py
        if sym_name in file_symbols.get(init_file, {}):
            return [(init_file, sym_name)], None

        # Explicit module-level `from ... import sym_name` in __init__.py
        mod_bindings = scoped_bindings.get(init_file, {}).get("<module>", {}).get(sym_name, [])
        matches: List[Tuple[str, str]] = []
        for b in mod_bindings:
            if b["kind"] == "from_symbol":
                sub_files, _ = _resolve_module_files(init_file, b["level"], b["module"])
                for sf in sub_files:
                    orig = b["orig_name"]
                    if orig in file_symbols.get(sf, {}):
                        matches.append((sf, orig))
                    elif sf.endswith("/__init__.py") or sf == "__init__.py":
                        sub_matches, _ = _resolve_package_init_reexport(sf, orig, visited)
                        matches.extend(sub_matches)
        # Deduplicate preserving order
        seen: Set[Tuple[str, str]] = set()
        unique = []
        for m in matches:
            if m not in seen:
                seen.add(m)
                unique.append(m)
        return unique, None

    def _resolve_from_target(
        caller_file: str,
        binding: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Resolve a `from module import orig_name` binding to either:
        - symbol(s) in module_file
        - submodule(s) when `module` is a package and `orig_name` is a submodule
        - ambiguous if both a package export and a submodule exist
        - external if positively confirmed external
        - unresolved otherwise
        """
        level = binding["level"]
        mod = binding["module"]
        orig = binding["orig_name"]
        raw = binding["raw"]

        mod_files, err = _resolve_module_files(caller_file, level, mod)
        if err:
            return {"status": "unresolved", "resolution_kind": "invalid_relative_import", "reason": err, "targets": []}

        # Submodule check: `from pkg import name` (or `from . import name`)
        submod_name = f"{mod}.{orig}" if mod else orig
        submod_files, _ = _resolve_module_files(caller_file, level, submod_name)

        symbol_targets: List[Tuple[str, str, str]] = []  # (file, symbol, kind)
        for mf in mod_files:
            if orig in file_symbols.get(mf, {}):
                kind = "relative_import" if level >= 1 else "from_import"
                symbol_targets.append((mf, orig, kind))
            elif mf.endswith("/__init__.py") or mf == "__init__.py":
                reexports, _ = _resolve_package_init_reexport(mf, orig)
                for rf, rs in reexports:
                    kind = "relative_import" if level >= 1 else "package_init"
                    symbol_targets.append((rf, rs, kind))

        submod_targets: List[Tuple[str, str, str]] = []
        for sf in submod_files:
            kind = "relative_import" if level >= 1 else "from_import"
            submod_targets.append((sf, "<module>", kind))

        # Conservative handling when BOTH package export AND submodule exist
        if symbol_targets and submod_targets:
            all_cands = [
                {"target_id": _make_node_id(f, s), "target_file": f, "target_symbol": s}
                for f, s, _ in (symbol_targets + submod_targets)
            ]
            return {
                "status": "ambiguous",
                "resolution_kind": "package_export_or_submodule",
                "reason": f"Ambiguous '{raw}': both package export and submodule exist",
                "targets": all_cands,
            }

        combined = symbol_targets or submod_targets
        if len(combined) == 1:
            tf, ts, kind = combined[0]
            return {
                "status": "resolved",
                "resolution_kind": kind,
                "reason": f"Resolved via `{raw}`",
                "targets": [{"target_id": _make_node_id(tf, ts), "target_file": tf, "target_symbol": ts}],
            }
        if len(combined) > 1:
            all_cands = [
                {"target_id": _make_node_id(f, s), "target_file": f, "target_symbol": s}
                for f, s, _ in combined
            ]
            return {
                "status": "ambiguous",
                "resolution_kind": "duplicate_source_root",
                "reason": f"Ambiguous `{raw}`: multiple repository files match",
                "targets": all_cands,
            }

        # Not found in repo
        if mod_files:
            return {
                "status": "unresolved",
                "resolution_kind": "missing_symbol",
                "reason": f"Symbol '{orig}' not found in repository module '{mod or '.'}'",
                "targets": [],
            }

        if level == 0 and _is_known_external_module(mod, repo_top_packages):
            return {
                "status": "external",
                "resolution_kind": "stdlib_or_third_party",
                "reason": f"External module '{mod}' via `{raw}`",
                "targets": [],
            }

        return {
            "status": "unresolved",
            "resolution_kind": "missing_module",
            "reason": f"Module '{mod or '.'}' not found in repository and not confirmed external",
            "targets": [],
        }

    # 4. Resolve all calls across all Python files
    edges: List[Dict[str, Any]] = []
    stats = {
        "total_calls": 0,
        "resolved": 0,
        "ambiguous": 0,
        "external": 0,
        "unresolved": 0,
    }

    for norm_path in sorted_py_paths:
        calls = file_calls[norm_path]
        f_syms = file_symbols[norm_path]

        for call in calls:
            stats["total_calls"] += 1
            caller = call["caller"]
            caller_type = call["caller_type"]
            call_line = call["call_line"]
            raw_callee = call["raw_callee"]
            callee_type = call["callee_type"]
            receiver = call["receiver"]
            method_name = call["method_name"]
            is_method_call = call["is_method_call"]
            shadowed_by_param = call["shadowed_by_param"]
            shadowed_by_local = call["shadowed_by_local"]

            caller_id = _make_node_id(norm_path, caller)
            if caller_id not in nodes:
                nodes[caller_id] = {
                    "id": caller_id,
                    "file_path": norm_path,
                    "symbol_name": caller,
                    "symbol_type": caller_type,
                    "start_line": call["caller_start_line"],
                    "end_line": call["caller_end_line"],
                }

            scope_chain = _get_lexical_scope_chain(caller, caller_type, f_syms)

            def _emit_edge(
                status: str,
                resolution_kind: str,
                reason: str,
                target_id: Optional[str] = None,
                target_file: Optional[str] = None,
                target_symbol: Optional[str] = None,
                candidates: Optional[List[Dict[str, str]]] = None,
            ):
                stats[status] += 1
                edges.append({
                    "caller_id": caller_id,
                    "caller_file": norm_path,
                    "caller_symbol": caller,
                    "call_line": call_line,
                    "raw_callee": raw_callee,
                    "target_id": target_id,
                    "target_file": target_file,
                    "target_symbol": target_symbol,
                    "status": status,
                    "resolution_kind": resolution_kind,
                    "reason": reason,
                    "candidates": candidates or [],
                })

            # Gate 1: Lexical shadowing by parameter or non-import local
            if shadowed_by_param:
                _emit_edge("unresolved", "shadowed", f"'{raw_callee}' is shadowed by an enclosing parameter")
                continue

            if shadowed_by_local:
                # Check if local shadowing came from a function/method-scoped import in the shadowing scope
                ident = raw_callee if callee_type == "identifier" else (receiver.split(".")[0] if receiver else "")
                shadow_scope = call.get("shadowed_in_scope")
                local_imp = None
                if ident:
                    file_scopes = scoped_bindings.get(norm_path, {})
                    if shadow_scope:
                        if shadow_scope in file_scopes and ident in file_scopes[shadow_scope]:
                            local_imp = file_scopes[shadow_scope][ident]
                    else:
                        for s_name, _ in scope_chain:
                            if s_name != "<module>" and s_name in file_scopes and ident in file_scopes[s_name]:
                                local_imp = file_scopes[s_name][ident]
                                break
                if not local_imp:
                    _emit_edge("unresolved", "shadowed", f"'{raw_callee}' is shadowed by a local variable or inner definition")
                    continue

            # Gate 2: self.method() / cls.method()
            if is_method_call and method_name:
                # Identify enclosing class name
                cls_name = None
                if caller_type in ("method", "async_method") and "." in caller:
                    # Handle Class.method or outer.Class.method
                    cls_part = caller.rsplit(".", 1)[0]
                    if f"{cls_part}.{method_name}" in f_syms:
                        cls_name = cls_part
                    else:
                        short_cls = cls_part.split(".")[-1]
                        if f"{short_cls}.{method_name}" in f_syms:
                            cls_name = short_cls

                if cls_name and f"{cls_name}.{method_name}" in f_syms:
                    tsym = f"{cls_name}.{method_name}"
                    _emit_edge(
                        "resolved",
                        "intra_class",
                        f"Resolved {receiver}.{method_name}() on enclosing class '{cls_name}'",
                        target_id=_make_node_id(norm_path, tsym),
                        target_file=norm_path,
                        target_symbol=tsym,
                    )
                else:
                    _emit_edge(
                        "unresolved",
                        "unresolved_method",
                        f"Method '{method_name}' not defined directly on enclosing class in '{norm_path}'",
                    )
                continue

            # Gate 3: Complex or chained non-dotted expressions
            if callee_type == "complex" or (callee_type == "attribute" and (not receiver or not DOTTED_IDENT_RE.match(receiver))):
                _emit_edge(
                    "unresolved",
                    "dynamic_or_complex",
                    f"Dynamic or complex call expression '{raw_callee}' cannot be statically resolved",
                )
                continue

            # Gate 4: Direct identifier call
            if callee_type == "identifier":
                # 4a. Check scoped import binding first if inside a function/method (local import shadows module)
                bindings = _find_binding(norm_path, scope_chain, raw_callee)

                # If a module-level definition exists in same file AND binding is only at module level or absent:
                has_local_scope_import = False
                if bindings:
                    file_scopes = scoped_bindings.get(norm_path, {})
                    for s_name, _ in scope_chain:
                        if s_name != "<module>" and s_name in file_scopes and raw_callee in file_scopes[s_name]:
                            has_local_scope_import = True
                            break

                if not has_local_scope_import and raw_callee in f_syms:
                    _emit_edge(
                        "resolved",
                        "same_module",
                        f"Resolved '{raw_callee}' in same file '{norm_path}'",
                        target_id=_make_node_id(norm_path, raw_callee),
                        target_file=norm_path,
                        target_symbol=raw_callee,
                    )
                    continue

                if bindings:
                    b = bindings[-1]  # last binding in scope wins
                    if b["kind"] == "from_symbol":
                        res = _resolve_from_target(norm_path, b)
                        if res["status"] == "resolved":
                            t = res["targets"][0]
                            _emit_edge("resolved", res["resolution_kind"], res["reason"], t["target_id"], t["target_file"], t["target_symbol"])
                        elif res["status"] == "ambiguous":
                            _emit_edge("ambiguous", res["resolution_kind"], res["reason"], candidates=res["targets"])
                        else:
                            _emit_edge(res["status"], res["resolution_kind"], res["reason"])
                        continue
                    else:
                        # Calling an imported module identifier directly (not a callable function)
                        mod = b["module"]
                        if _is_known_external_module(mod, repo_top_packages):
                            _emit_edge("external", "stdlib_or_third_party", f"Call on external module '{mod}'")
                        else:
                            _emit_edge("unresolved", "non_callable_module", f"'{raw_callee}' is bound to module '{mod}', not a function/class")
                        continue

                # 4b. Wildcard imports in scope
                wcs = _find_wildcards(norm_path, scope_chain)
                wc_matches: List[Tuple[str, str]] = []
                wc_external = False
                for wc in wcs:
                    w_files, _ = _resolve_module_files(norm_path, wc["level"], wc["module"])
                    if w_files:
                        for wf in w_files:
                            if raw_callee in file_symbols.get(wf, {}):
                                wc_matches.append((wf, raw_callee))
                    elif wc["level"] == 0 and _is_known_external_module(wc["module"], repo_top_packages):
                        wc_external = True

                if len(wc_matches) == 1:
                    wf, ws = wc_matches[0]
                    _emit_edge("resolved", "wildcard_import", f"Resolved '{raw_callee}' via wildcard import in '{wf}'", _make_node_id(wf, ws), wf, ws)
                    continue
                elif len(wc_matches) > 1:
                    cands = [{"target_id": _make_node_id(f, s), "target_file": f, "target_symbol": s} for f, s in wc_matches]
                    _emit_edge("ambiguous", "wildcard_import", f"Multiple wildcard imports define '{raw_callee}'", candidates=cands)
                    continue

                # 4c. Python builtins
                if raw_callee in BUILTIN_NAMES:
                    _emit_edge("external", "builtin", f"Python builtin '{raw_callee}'")
                    continue

                if wc_external:
                    _emit_edge("unresolved", "wildcard_unknown", f"'{raw_callee}' may come from external wildcard import; unresolved statically")
                    continue

                _emit_edge("unresolved", "no_evidence", f"No local definition or import found for '{raw_callee}' in '{norm_path}'")
                continue

            # Gate 5: Dotted attribute call (e.g. mod.func(), pkg.sub.func(), alias.func(), Cls.method())
            if callee_type == "attribute" and receiver and method_name:
                parts = receiver.split(".")
                head = parts[0]
                tail = parts[1:]

                bindings = _find_binding(norm_path, scope_chain, head)
                if not bindings:
                    # Check if head is a class defined in the same file (e.g. MyClass.from_dict())
                    if not tail and head in f_syms and f_syms[head].get("type") == "class":
                        cls_meth = f"{head}.{method_name}"
                        if cls_meth in f_syms:
                            _emit_edge(
                                "resolved",
                                "same_module_class_method",
                                f"Resolved '{raw_callee}' on local class '{head}'",
                                _make_node_id(norm_path, cls_meth),
                                norm_path,
                                cls_meth,
                            )
                        else:
                            _emit_edge("unresolved", "unresolved_method", f"Method '{method_name}' not found on class '{head}'")
                    else:
                        _emit_edge("unresolved", "no_receiver_binding", f"Receiver '{receiver}' has no static import or class binding")
                    continue

                b = bindings[-1]
                # Expand receiver prefix using the binding
                candidate_mod_paths: List[str] = []

                if b["kind"] == "module_alias":
                    expanded = f"{b['module']}.{'.'.join(tail)}" if tail else b["module"]
                    candidate_mod_paths.append(expanded)
                elif b["kind"] == "module_root":
                    # `import a.b.c` binds `a`. The call's `receiver` is e.g. `a.b.c` (valid)
                    # or `a.b` (valid prefix) or `a.other` (only `a` was imported, check longest prefix).
                    candidate_mod_paths.append(receiver)
                elif b["kind"] == "from_symbol":
                    # Could be: `from pkg import submod` -> `submod.fn()` OR `from pkg import MyClass` -> `MyClass.fn()`
                    from_res = _resolve_from_target(norm_path, b)
                    if from_res["status"] == "resolved":
                        t = from_res["targets"][0]
                        tf = t["target_file"]
                        ts = t["target_symbol"]
                        if ts == "<module>":
                            # It's a submodule! Look up `method_name` inside `tf` (if tail is empty)
                            if not tail:
                                if method_name in file_symbols.get(tf, {}):
                                    _emit_edge(
                                        "resolved",
                                        "from_module_attr",
                                        f"Resolved '{raw_callee}' via submodule `{b['raw']}`",
                                        _make_node_id(tf, method_name),
                                        tf,
                                        method_name,
                                    )
                                    continue
                                elif tf.endswith("/__init__.py") or tf == "__init__.py":
                                    reexports, _ = _resolve_package_init_reexport(tf, method_name)
                                    if len(reexports) == 1:
                                        rf, rs = reexports[0]
                                        _emit_edge("resolved", "package_init", f"Resolved '{raw_callee}' via package __init__", _make_node_id(rf, rs), rf, rs)
                                        continue
                                _emit_edge("unresolved", "missing_symbol", f"Symbol '{method_name}' not found in submodule '{tf}'")
                                continue
                            else:
                                # e.g. `submod.Cls.method()` or deeper submodule
                                cls_meth = f"{'.'.join(tail)}.{method_name}"
                                if len(tail) == 1 and cls_meth in file_symbols.get(tf, {}):
                                    _emit_edge("resolved", "from_module_class_method", f"Resolved '{raw_callee}' via `{b['raw']}`", _make_node_id(tf, cls_meth), tf, cls_meth)
                                    continue
                                _emit_edge("unresolved", "unresolved_attr_chain", f"Attribute chain '{raw_callee}' could not be statically resolved in '{tf}'")
                                continue
                        else:
                            # `ts` is a symbol (class/function) in `tf`
                            if not tail and file_symbols.get(tf, {}).get(ts, {}).get("type") == "class":
                                cls_meth = f"{ts}.{method_name}"
                                if cls_meth in file_symbols.get(tf, {}):
                                    _emit_edge("resolved", "imported_class_method", f"Resolved '{raw_callee}' on imported class '{ts}'", _make_node_id(tf, cls_meth), tf, cls_meth)
                                    continue
                            _emit_edge("unresolved", "untyped_instance_or_attr", f"Cannot statically resolve '.{method_name}' on imported symbol '{ts}'")
                            continue
                    elif from_res["status"] == "external":
                        _emit_edge("external", "stdlib_or_third_party", f"Call on external symbol '{b['module']}.{b['orig_name']}'")
                        continue
                    elif from_res["status"] == "ambiguous":
                        _emit_edge("ambiguous", from_res["resolution_kind"], from_res["reason"], candidates=from_res["targets"])
                        continue
                    else:
                        _emit_edge("unresolved", from_res["resolution_kind"], from_res["reason"])
                        continue

                # Longest valid module-prefix matching for `module_alias` / `module_root`
                if candidate_mod_paths:
                    target_mod = candidate_mod_paths[0]
                    mod_parts = target_mod.split(".")
                    resolved_edge = False

                    for split_idx in range(len(mod_parts), 0, -1):
                        prefix_mod = ".".join(mod_parts[:split_idx])
                        rem_parts = mod_parts[split_idx:]
                        matched_files = module_to_files.get(prefix_mod, [])

                        if not matched_files:
                            continue

                        # Exact module match (rem_parts is empty)
                        if not rem_parts:
                            sym_matches: List[Tuple[str, str]] = []
                            for mf in matched_files:
                                if method_name in file_symbols.get(mf, {}):
                                    sym_matches.append((mf, method_name))
                                elif mf.endswith("/__init__.py") or mf == "__init__.py":
                                    reexports, _ = _resolve_package_init_reexport(mf, method_name)
                                    sym_matches.extend(reexports)

                            if len(sym_matches) == 1:
                                mf, ms = sym_matches[0]
                                _emit_edge("resolved", "module_import", f"Resolved '{raw_callee}' via `{b['raw']}`", _make_node_id(mf, ms), mf, ms)
                                resolved_edge = True
                                break
                            elif len(sym_matches) > 1:
                                cands = [{"target_id": _make_node_id(f, s), "target_file": f, "target_symbol": s} for f, s in sym_matches]
                                _emit_edge("ambiguous", "duplicate_source_root", f"Ambiguous '{raw_callee}': multiple source roots match '{prefix_mod}'", candidates=cands)
                                resolved_edge = True
                                break
                            else:
                                _emit_edge("unresolved", "missing_symbol", f"Symbol '{method_name}' not found in module '{prefix_mod}'")
                                resolved_edge = True
                                break

                        # One remaining part: could be `module.ClassName.method()`
                        elif len(rem_parts) == 1:
                            cls_meth = f"{rem_parts[0]}.{method_name}"
                            cls_matches = [(mf, cls_meth) for mf in matched_files if cls_meth in file_symbols.get(mf, {})]
                            if len(cls_matches) == 1:
                                mf, ms = cls_matches[0]
                                _emit_edge("resolved", "module_class_method", f"Resolved '{raw_callee}' via `{b['raw']}`", _make_node_id(mf, ms), mf, ms)
                                resolved_edge = True
                                break
                            elif len(cls_matches) > 1:
                                cands = [{"target_id": _make_node_id(f, s), "target_file": f, "target_symbol": s} for f, s in cls_matches]
                                _emit_edge("ambiguous", "duplicate_source_root", f"Ambiguous '{raw_callee}': multiple source roots match", candidates=cands)
                                resolved_edge = True
                                break

                    if not resolved_edge:
                        if _is_known_external_module(target_mod, repo_top_packages):
                            _emit_edge("external", "stdlib_or_third_party", f"External module call '{raw_callee}' via `{b['raw']}`")
                        else:
                            _emit_edge("unresolved", "missing_module", f"Module '{target_mod}' not found in repository and not confirmed external")

    return {
        "repo_id": repo_id,
        "nodes": nodes,
        "edges": edges,
        "stats": stats,
    }
