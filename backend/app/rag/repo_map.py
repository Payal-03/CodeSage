"""
Repository file map and module summary builder.

Generates a deterministic, rule-based repository structure map and concise module summaries
without external LLM calls or cloud dependencies.
"""

import ast
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Optional, Union

# Canonical project-root storage path (independent of process CWD)
PROJECT_ROOT = Path(__file__).resolve().parents[3]
REPO_MAPS_DIR = PROJECT_ROOT / "repo_maps"

try:
    from app.rag.chunker import is_test_file
except ImportError:
    def is_test_file(file_path: str) -> bool:
        p = Path(str(file_path).replace("\\", "/"))
        name = p.name.lower()
        parts = [part.lower() for part in p.parts]

        if any(part in ("tests", "test", "__tests__") for part in parts):
            return True

        if name in ("test_parser.py", "test_chunker.py"):
            return True

        if name in ("test_runner.py", "test_utils.py"):
            return False

        if name.startswith("test_") or name.endswith("_test.py"):
            return True

        frontend_test_suffixes = (
            ".test.js", ".test.jsx", ".test.ts", ".test.tsx",
            ".spec.js", ".spec.jsx", ".spec.ts", ".spec.tsx"
        )
        if any(name.endswith(suffix) for suffix in frontend_test_suffixes):
            return True

        return False


def _is_boilerplate_docstring_line(line: str) -> bool:
    """
    Checks whether a docstring line contains boilerplate rather than content description.
    Detects copyright notices, license terms, author metadata, dates, and placeholders.
    """
    l = line.lower().strip()
    if not l:
        return True

    # Copyright notices
    if (l.startswith("copyright") or "©" in l or "(c)" in l or 
        "all rights reserved" in l):
        return True

    # License notices
    if (l.startswith("license") or l.startswith("licensed under") or 
        "spdx-license-identifier" in l or "mit license" in l or 
        "apache license" in l or "gnu general public license" in l or
        "bsd license" in l):
        return True

    # Author names and contributor metadata
    if (l.startswith("author") or l.startswith("@author") or 
        l.startswith("created by") or l.startswith("written by") or 
        l.startswith("maintainer") or l.startswith("contributor")):
        return True

    # Date-only and timestamps
    if (l.startswith("date:") or l.startswith("created:") or 
        l.startswith("created on") or l.startswith("last modified") or
        re.match(r'^(date|created|updated)?\s*[:=-]?\s*\d{4}[-/.]\d{1,2}[-/.]\d{1,2}', l)):
        return True

    # Meaningless placeholders / TODOs
    if l.startswith("todo") or l in ("module", "docstring", "module docstring", "python module", "untitled"):
        return True

    return False


def extract_module_docstring(content: str) -> Optional[str]:
    """
    Extracts the first meaningful line of a Python module docstring if present.
    Ignores boilerplate lines (copyright, authors, dates, license).
    Returns None if no descriptive docstring line exists, allowing symbol/framework fallback.
    """
    if not content or not content.strip():
        return None

    raw_doc = None
    try:
        parsed = ast.parse(content)
        raw_doc = ast.get_docstring(parsed)
    except Exception:
        # Regex fallback if ast.parse fails
        match = re.match(r'^\s*(?:"""|\'\'\')(.*?)(?:"""|\'\'\')', content, re.DOTALL)
        if match:
            raw_doc = match.group(1).strip()

    if not raw_doc or not raw_doc.strip():
        return None

    # Inspect lines in docstring and skip boilerplate
    for line in raw_doc.strip().splitlines():
        clean_line = line.strip().strip("\"' \t")
        if not clean_line:
            continue
        if _is_boilerplate_docstring_line(clean_line):
            continue
        if len(clean_line) > 120:
            clean_line = clean_line[:117].rstrip() + "..."
        return clean_line

    return None


def extract_primary_symbols(symbols: list[dict]) -> list[str]:
    """
    Extracts high-level class, function, and method names from parsed AST symbols,
    filtering out variable assignments and import statements.
    """
    if not symbols:
        return []

    primary = []
    for s in symbols:
        if not isinstance(s, dict):
            continue
        stype = s.get("type", "")
        name = s.get("name", "")
        if name and stype in ("class", "function", "async_function", "method"):
            if name not in primary:
                primary.append(name)
    return primary


def _match_framework_patterns(content: str, file_name: str, ext: str) -> Optional[str]:
    """
    Detects framework or technology patterns grounded strictly in scanned source content.
    Returns None if no supported pattern is found.
    """
    if not content or not content.strip():
        return None

    # Skip non-code files (like text, markdown, or config files) from code framework matching
    if ext in (".txt", ".md", ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv") and file_name != "dockerfile":
        return None

    # Streamlit
    if ("streamlit" in content or "st." in content) and ext in (".py", ""):
        if any(term in content for term in ("st.set_page_config", "st.title", "st.sidebar", "st.chat_message", "st.button")):
            return "Streamlit interactive web application"
        if "import streamlit" in content or "from streamlit" in content:
            return "Streamlit web application interface"

    # FastAPI / API routes
    if ("from fastapi" in content or "import fastapi" in content or "APIRouter" in content or "FastAPI(" in content):
        if any(endpoint in content for endpoint in ("@app.get", "@app.post", "@router.get", "@router.post", "@app.put", "@app.delete")):
            return "FastAPI application with REST API endpoints"
        if "FastAPI(" in content:
            return "FastAPI application initialization"
        return "FastAPI routing module"

    # Flask
    if ("from flask" in content or "import flask" in content) and "Flask(" in content:
        return "Flask web application"

    # Unit / Integration test frameworks
    if ("unittest.TestCase" in content or "import pytest" in content or "def test_" in content) and (ext == ".py" or "test" in file_name):
        return "Unit and integration test cases"

    # Pydantic data validation
    if "BaseModel" in content and ("from pydantic" in content or "import pydantic" in content):
        return "Pydantic data models and validation schemas"

    # ChromaDB / Vector store
    if "chromadb" in content and ("import " in content or "Client" in content):
        return "ChromaDB vector database integration"

    # Tree-sitter AST syntax parsing
    if ("tree_sitter" in content or "tree-sitter" in content) and ("parser" in content.lower() or "import" in content):
        return "Tree-sitter AST syntax parsing utilities"

    # BM25 Search
    if ("rank_bm25" in content or "BM25Okapi" in content) and ("import" in content or "BM25" in content):
        return "BM25 text ranking and search index"

    # Ollama / LLM client
    if ("ollama" in content or "OLLAMA_URL" in content) and ("import" in content or "http" in content or "request" in content):
        return "Ollama LLM client integration"

    # Dockerfile patterns
    if file_name == "dockerfile" or ("FROM " in content and ("WORKDIR " in content or "RUN " in content)):
        return "Docker container build specification"

    return None


def _get_filename_summary(file_name: str, ext: str) -> Optional[str]:
    """
    Provides a deterministic summary based on well-known file names and file extensions.
    """
    fn_lower = file_name.lower()
    exact_names = {
        "readme.md": "Project documentation and overview",
        "readme.txt": "Project documentation and overview",
        "readme": "Project documentation and overview",
        "requirements.txt": "Python package dependencies",
        "requirements-dev.txt": "Python development dependencies",
        "setup.py": "Python package build and distribution configuration",
        "setup.cfg": "Python package configuration",
        "pyproject.toml": "Python project configuration and build dependencies",
        "package.json": "Node.js package dependencies and scripts",
        ".gitignore": "Git version control ignore rules",
        "dockerfile": "Docker container build specification",
        "docker-compose.yml": "Docker Compose multi-service definition",
        "docker-compose.yaml": "Docker Compose multi-service definition",
        "license": "Project license agreement",
        "license.txt": "Project license agreement",
        "license.md": "Project license agreement",
        ".env.example": "Environment variables template",
    }
    if fn_lower in exact_names:
        return exact_names[fn_lower]

    ext_map = {
        ".py": "Python source file",
        ".js": "JavaScript source file",
        ".ts": "TypeScript source file",
        ".jsx": "React JSX component",
        ".tsx": "React TSX component",
        ".json": "JSON configuration or data file",
        ".yaml": "YAML configuration file",
        ".yml": "YAML configuration file",
        ".toml": "TOML configuration file",
        ".md": "Markdown documentation file",
        ".txt": "Text document",
        ".html": "HTML document template",
        ".css": "CSS stylesheet",
        ".sh": "Shell automation script",
        ".sql": "SQL database script",
        ".java": "Java source file",
        ".c": "C source file",
        ".cpp": "C++ source file",
        ".h": "C/C++ header file",
        ".cs": "C# source file",
        ".go": "Go source file",
        ".rs": "Rust source file"
    }
    return ext_map.get(ext)


def generate_file_summary(file_info: dict) -> str:
    """
    Generates a concise, deterministic summary for a scanned file.

    Follows a strict 4-tier precedence:
    1. Python module docstring, if present.
    2. Actual extracted symbols and their names.
    3. Framework or technology patterns found in file content.
    4. File extension and filename-based fallback.
    """
    if not isinstance(file_info, dict):
        return "Unknown file"

    content = file_info.get("content", "") or ""
    symbols = file_info.get("symbols", []) or []
    path = file_info.get("file_path", "") or ""
    p = Path(path) if path else None
    ext = (file_info.get("extension") or (p.suffix if p else "")).lower()
    file_name = p.name.lower() if p else ""

    if not content.strip():
        fn_fallback = _get_filename_summary(file_name, ext)
        if fn_fallback:
            return f"Empty {fn_fallback.lower()}"
        return "Empty file"

    # Tier 1: Python module docstring if present
    if ext == ".py" or (not ext and "def " in content):
        docstring = extract_module_docstring(content)
        if docstring:
            return docstring

    # Tier 2: Extracted primary symbols and their names
    primary_syms = extract_primary_symbols(symbols)
    if primary_syms:
        classes = [s["name"] for s in symbols if isinstance(s, dict) and s.get("type") == "class"]
        funcs = [s["name"] for s in symbols if isinstance(s, dict) and s.get("type") in ("function", "async_function")]

        if classes and funcs:
            cls_repr = ", ".join(classes[:2]) + ("..." if len(classes) > 2 else "")
            fn_repr = ", ".join(funcs[:2]) + ("..." if len(funcs) > 2 else "")
            return f"Defines class {cls_repr} and function(s) {fn_repr}"
        elif classes:
            cls_repr = ", ".join(classes[:3]) + ("..." if len(classes) > 3 else "")
            return f"Defines class(es) {cls_repr}"
        elif funcs:
            fn_repr = ", ".join(funcs[:4]) + ("..." if len(funcs) > 4 else "")
            return f"Defines function(s) {fn_repr}"
        else:
            sym_repr = ", ".join(primary_syms[:4]) + ("..." if len(primary_syms) > 4 else "")
            return f"Defines {sym_repr}"

    # Tier 3: Framework or technology patterns found in file content
    pattern_summary = _match_framework_patterns(content, file_name, ext)
    if pattern_summary:
        return pattern_summary

    # Tier 4: File extension and filename-based fallback
    fallback = _get_filename_summary(file_name, ext)
    if fallback:
        return fallback

    if ext:
        return f"{ext.lstrip('.').upper()} source file"
    return "Source file"


def _empty_relationships() -> dict:
    """Return a clean, empty deterministic relationships structure."""
    return {
        "stats": {
            "total_calls": 0,
            "resolved": 0,
            "ambiguous": 0,
            "external": 0,
            "unresolved": 0,
        },
        "module_dependencies": {},
        "resolved_calls": [],
        "file_connections": {},
        "unresolved_summary": {
            "ambiguous": 0,
            "external": 0,
            "unresolved": 0,
        },
    }


def _norm_rel_path(path: Any) -> str:
    """Normalize a path string to POSIX relative format."""
    if not path:
        return ""
    return Path(str(path).replace("\\", "/")).as_posix().lstrip("./")


def summarize_call_graph_relationships(
    call_graph: Optional[dict],
    repo_id: Optional[str] = None,
) -> dict:
    """
    Distills a call graph produced by `build_call_graph()` into compact, deterministic
    repository-level relationship metadata suitable for storage in `repo_map.json`
    and future architectural RAG queries.

    Only edges with `status == "resolved"` are included in `module_dependencies`,
    `resolved_calls`, and `file_connections`. Ambiguous, external, and unresolved
    calls are counted separately in `stats` and `unresolved_summary` and never
    promoted to confirmed dependencies.

    Handles missing, empty, malformed, or repository-mismatched graph data safely.
    """
    if not isinstance(call_graph, dict):
        return _empty_relationships()

    # Enforce strict repository isolation if both identifiers are present
    graph_repo_id = call_graph.get("repo_id")
    if repo_id is not None and graph_repo_id is not None and str(graph_repo_id) != str(repo_id):
        return _empty_relationships()

    raw_edges = call_graph.get("edges")
    if not isinstance(raw_edges, list):
        return _empty_relationships()

    counts = {
        "total_calls": 0,
        "resolved": 0,
        "ambiguous": 0,
        "external": 0,
        "unresolved": 0,
    }

    outgoing_by_file: dict[str, set[str]] = {}
    incoming_by_file: dict[str, set[str]] = {}
    seen_calls: set[tuple[str, str, str]] = set()
    resolved_calls: list[dict] = []

    for edge in raw_edges:
        if not isinstance(edge, dict):
            continue

        status = edge.get("status")
        if status not in ("resolved", "ambiguous", "external", "unresolved"):
            continue

        counts["total_calls"] += 1
        counts[status] += 1

        if status != "resolved":
            continue

        caller_file = _norm_rel_path(edge.get("caller_file"))
        target_file = _norm_rel_path(edge.get("target_file"))
        caller_id = edge.get("caller_id")
        target_id = edge.get("target_id")

        if not caller_file or not target_file or not caller_id or not target_id:
            continue

        # Only cross-module edges become file-level dependencies and connections
        if caller_file == target_file:
            continue

        resolution_kind = str(edge.get("resolution_kind") or "resolved")
        outgoing_by_file.setdefault(caller_file, set()).add(target_file)
        incoming_by_file.setdefault(target_file, set()).add(caller_file)

        call_key = (str(caller_id), str(target_id), resolution_kind)
        if call_key not in seen_calls:
            seen_calls.add(call_key)
            resolved_calls.append({
                "caller": str(caller_id),
                "target": str(target_id),
                "caller_file": caller_file,
                "target_file": target_file,
                "resolution_kind": resolution_kind,
            })

    module_dependencies = {
        f: sorted(targets)
        for f, targets in sorted(outgoing_by_file.items())
    }

    all_connected_files = sorted(set(outgoing_by_file.keys()) | set(incoming_by_file.keys()))
    file_connections = {}
    for f in all_connected_files:
        out_files = sorted(outgoing_by_file.get(f, set()))
        in_files = sorted(incoming_by_file.get(f, set()))
        file_connections[f] = {
            "outgoing_files": out_files,
            "incoming_files": in_files,
            "outgoing_count": len(out_files),
            "incoming_count": len(in_files),
        }

    resolved_calls.sort(key=lambda c: (c["caller"], c["target"], c["resolution_kind"]))

    return {
        "stats": counts,
        "module_dependencies": module_dependencies,
        "resolved_calls": resolved_calls,
        "file_connections": file_connections,
        "unresolved_summary": {
            "ambiguous": counts["ambiguous"],
            "external": counts["external"],
            "unresolved": counts["unresolved"],
        },
    }


def build_repository_map(
    files: list[dict],
    repo_id: Optional[str] = None,
    call_graph: Optional[dict] = None,
) -> dict:
    """
    Constructs a complete structured repository map grouping arbitrary repositories
    into root components, logical modules, file summaries, and compact deterministic
    cross-module call relationships derived from `build_call_graph()`.

    Returns:
        dict: {
            "repo_id": Optional[str],
            "total_files": int,
            "root_components": list[str],
            "modules": dict[str, list[dict]],
            "files": list[dict],
            "relationships": dict
        }
    """
    if not files:
        return {
            "repo_id": repo_id,
            "total_files": 0,
            "root_components": [],
            "modules": {},
            "files": [],
            "relationships": _empty_relationships(),
        }

    processed_files = []
    deduped_inputs = []
    modules: dict[str, list[dict]] = {}
    root_components_set = set()
    seen_paths = set()

    for file_info in files:
        if not isinstance(file_info, dict):
            continue

        raw_path = file_info.get("file_path") or ""
        # Normalize Windows backslashes and relative path separators
        norm_path = Path(str(raw_path).replace("\\", "/")).as_posix()

        # Deduplication Rule: First occurrence wins.
        # The first entry for any given normalized relative path is preserved, and any
        # subsequent duplicate occurrences are safely discarded to ensure idempotence
        # and prevent duplicate file entries from inflating total_files.
        if norm_path in seen_paths:
            continue
        seen_paths.add(norm_path)
        deduped_inputs.append(file_info)

        p = Path(norm_path)
        ext = (file_info.get("extension") or p.suffix).lower()
        content = file_info.get("content", "") or ""
        symbols = file_info.get("symbols", []) or []

        is_test = is_test_file(norm_path)
        primary_syms = extract_primary_symbols(symbols)
        summary = generate_file_summary(file_info)

        # Directory / module grouping
        parent = p.parent.as_posix()
        module_path = "." if parent in ("", ".") else parent

        # Root component
        parts = p.parts
        if len(parts) > 1:
            root_comp = parts[0]
        else:
            root_comp = "."
        root_components_set.add(root_comp)

        file_entry = {
            "file_path": norm_path,
            "is_test": is_test,
            "extension": ext,
            "summary": summary,
            "primary_symbols": primary_syms
        }

        processed_files.append(file_entry)

        if module_path not in modules:
            modules[module_path] = []
        modules[module_path].append(file_entry)

    sorted_root_components = sorted(list(root_components_set))
    sorted_modules = {k: modules[k] for k in sorted(modules.keys())}

    # Reuse `build_call_graph()` to produce compact confirmed relationship metadata
    effective_graph = call_graph
    if effective_graph is None:
        try:
            from app.rag.call_graph import build_call_graph
            effective_graph = build_call_graph(deduped_inputs, repo_id=repo_id)
        except Exception:
            effective_graph = None

    relationships = summarize_call_graph_relationships(effective_graph, repo_id=repo_id)

    return {
        "repo_id": repo_id,
        "total_files": len(processed_files),
        "root_components": sorted_root_components,
        "modules": sorted_modules,
        "files": processed_files,
        "relationships": relationships,
    }


def generate_compact_file_map_text(repo_map: dict, max_tokens: int = 250) -> str:
    """
    Generates a compact, readable architectural outline of modules and files.
    Prioritizes production files and key entry points over test files.
    Respects max_tokens and clearly indicates omitted files.

    Note on Token Estimation:
        Token counts are an empirical approximation (~1.33 tokens per word,
        or ~0.75 words per token), not exact model tokenization.
        For very small budgets (< 20 tokens) where a useful structural hierarchy
        cannot fit, a minimal truncation indicator is returned directly.
    """
    if not repo_map or not repo_map.get("files"):
        return "Repository is empty or contains no scanned files."

    all_files = repo_map.get("files", [])
    total_files = len(all_files)
    modules = repo_map.get("modules", {})
    if not modules:
        return "Repository contains no modules."

    # Minimum token threshold needed to render at least one module header and file
    MIN_OUTLINE_BUDGET = 20
    if max_tokens < MIN_OUTLINE_BUDGET:
        return f"... [{total_files} file(s) omitted due to token budget]"

    ENTRY_POINTS = {"main.py", "app.py", "streamlit_app.py", "index.py", "server.py", "manage.py", "cli.py"}

    # Sort modules: production modules first, test modules last
    def module_sort_key(mod_name: str) -> tuple[int, str]:
        is_test_mod = "test" in mod_name.lower()
        return (1 if is_test_mod else 0, mod_name)

    sorted_mod_names = sorted(modules.keys(), key=module_sort_key)

    lines = ["Repository Structure:"]
    current_word_count = len(lines[0].split())

    # Token-to-word budget approximation: 1 token ≈ 0.75 words (or ~1.33 tokens per word)
    max_words = int(max_tokens / 1.33)
    target_words = max(0, max_words - 8)

    included_files_count = 0
    budget_exhausted = False

    for mod_name in sorted_mod_names:
        mod_files = modules[mod_name]

        # Sort files within module: production entry points first, production files, test files last
        def file_sort_key(f: dict) -> tuple[int, int, str]:
            fname = Path(f.get("file_path", "")).name.lower()
            is_test = 1 if f.get("is_test", False) else 0
            is_entry = 0 if fname in ENTRY_POINTS else 1
            return (is_test, is_entry, fname)

        sorted_files = sorted(mod_files, key=file_sort_key)

        mod_header = f"{mod_name}/" if mod_name != "." else "root/"
        header_words = len(mod_header.split()) + 1

        header_added = False

        for f in sorted_files:
            file_name = Path(f.get("file_path", "")).name
            summary = f.get("summary", "")
            if len(summary) > 60:
                summary = summary[:57].rstrip() + "..."

            syms = f.get("primary_symbols", [])
            sym_text = f" ({', '.join(syms[:2])})" if syms and len(syms) <= 2 else ""

            file_line = f"    ├── {file_name}: {summary}{sym_text}"
            line_words = len(file_line.split())
            needed_words = (header_words if not header_added else 0) + line_words

            if current_word_count + needed_words > target_words:
                budget_exhausted = True
                break

            if not header_added:
                lines.append(f"  {mod_header}")
                current_word_count += header_words
                header_added = True

            lines.append(file_line)
            current_word_count += line_words
            included_files_count += 1

        if budget_exhausted:
            break

    # If the budget was too tight to include even one file
    if included_files_count == 0:
        return f"... [{total_files} file(s) omitted due to token budget]"

    omitted_count = total_files - included_files_count
    if omitted_count > 0:
        lines.append(f"  ... [{omitted_count} file(s) omitted due to token budget]")

    return "\n".join(lines)


def generate_compact_relationships_text(repo_map: dict, max_tokens: int = 200) -> str:
    """
    Formats persisted 4.3C call-graph relationship metadata into a compact,
    bounded text block for architectural RAG prompts.

    Only confirmed `status == "resolved"` cross-module relationships are listed
    as dependencies or caller->target edges. Ambiguous, external, and unresolved
    counts are shown separately in the summary line.

    Token counts use the same empirical word-based approximation as
    `generate_compact_file_map_text` (~1.33 tokens per word).
    """
    if not isinstance(repo_map, dict):
        return ""

    rels = repo_map.get("relationships")
    if not isinstance(rels, dict):
        return ""

    stats = rels.get("stats") if isinstance(rels.get("stats"), dict) else {}
    resolved_calls = rels.get("resolved_calls") if isinstance(rels.get("resolved_calls"), list) else []
    module_deps = rels.get("module_dependencies") if isinstance(rels.get("module_dependencies"), dict) else {}
    file_conns = rels.get("file_connections") if isinstance(rels.get("file_connections"), dict) else {}

    total_calls = stats.get("total_calls", 0)
    if not isinstance(total_calls, int):
        total_calls = 0

    if total_calls == 0 and not resolved_calls and not module_deps and not file_conns:
        return ""

    # Token-to-word approximation (~1.33 tokens per word)
    max_words = int(max_tokens / 1.33)
    if max_words < 15:
        return ""
    target_words = max(1, max_words - 8)

    header = "Confirmed Static Cross-Module Relationships (not runtime traces):"
    stats_line = (
        f"Stats: {total_calls} total | {stats.get('resolved', 0)} resolved | "
        f"{stats.get('ambiguous', 0)} ambiguous | {stats.get('external', 0)} external | "
        f"{stats.get('unresolved', 0)} unresolved"
    )

    lines = [header, stats_line]
    used_words = len(header.split()) + len(stats_line.split())

    # Collect deterministic candidate lines: dependencies, caller->target calls, file in/out counts
    entries: list[str] = []

    for src_file in sorted(module_deps.keys()):
        targets = module_deps.get(src_file)
        if not isinstance(targets, list) or not targets:
            continue
        clean_targets = [str(t) for t in targets if t]
        if clean_targets:
            entries.append(f"  dep: {src_file} -> {', '.join(clean_targets)}")

    for call in resolved_calls:
        if not isinstance(call, dict):
            continue
        caller = call.get("caller")
        target = call.get("target")
        if not caller or not target:
            continue
        kind = call.get("resolution_kind")
        suffix = f" ({kind})" if kind else ""
        entries.append(f"  call: {caller} -> {target}{suffix}")

    for fpath in sorted(file_conns.keys()):
        conn = file_conns.get(fpath)
        if not isinstance(conn, dict):
            continue
        in_c = conn.get("incoming_count", 0)
        out_c = conn.get("outgoing_count", 0)
        if in_c or out_c:
            entries.append(f"  conn: {fpath} (in: {in_c}, out: {out_c})")

    included = 0
    for entry in entries:
        ew = len(entry.split())
        if used_words + ew > target_words:
            break
        lines.append(entry)
        used_words += ew
        included += 1

    omitted = len(entries) - included
    if omitted > 0:
        lines.append(f"  ... [{omitted} relationship(s) omitted due to token budget]")

    return "\n".join(lines)


# =====================================================================
# Milestone 4.2B: Repository Map Storage and Persistence
# =====================================================================


def get_repo_identifier(repo_id: Optional[str] = None) -> str:
    """
    Derives a stable, sanitized, collision-resistant identifier for a repository.
    Reuses the canonical naming algorithm from vector_store to ensure 1:1 identity alignment.
    """
    if not repo_id or not str(repo_id).strip():
        return "codesage_default"

    clean = str(repo_id).strip().rstrip("/\\")
    if clean.endswith(".git"):
        clean = clean[:-4]

    parts = re.split(r"[/\\:]+", clean)
    if len(parts) >= 2:
        slug = f"{parts[-2]}_{parts[-1]}"
    elif parts:
        slug = parts[-1]
    else:
        slug = "repo"

    sanitized = re.sub(r"[^a-zA-Z0-9_-]", "_", slug).strip("_")
    if not sanitized:
        sanitized = "repo"

    short_hash = hashlib.sha256(clean.encode("utf-8")).hexdigest()[:8]
    base = f"cs_{sanitized}"[:45].rstrip("_")
    identifier = f"{base}_{short_hash}"

    identifier = re.sub(r"^[^a-zA-Z0-9]+", "c", identifier)
    identifier = re.sub(r"[^a-zA-Z0-9]+$", "0", identifier)

    return identifier


def get_repo_map_path(
    repo_id: Optional[str] = None,
    storage_dir: Optional[Union[str, Path]] = None
) -> Path:
    """
    Returns the repository-specific file path for storing a repository map JSON sidecar.
    """
    base_dir = Path(storage_dir) if storage_dir else REPO_MAPS_DIR
    ident = get_repo_identifier(repo_id)
    return base_dir / f"{ident}.json"


def save_repository_map(
    repo_map: dict,
    repo_id: Optional[str] = None,
    storage_dir: Optional[Union[str, Path]] = None
) -> Path:
    """
    Atomically persists a repository map dictionary as a JSON sidecar file.
    Creates parent directories if they do not exist.
    """
    if not isinstance(repo_map, dict):
        raise ValueError("repo_map must be a dictionary")

    effective_repo_id = repo_id if repo_id is not None else repo_map.get("repo_id")
    target_path = get_repo_map_path(effective_repo_id, storage_dir=storage_dir)

    target_path.parent.mkdir(parents=True, exist_ok=True)

    # Atomic write via temporary file
    temp_path = target_path.with_suffix(".tmp")
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(repo_map, f, indent=2, ensure_ascii=False)

    temp_path.replace(target_path)
    return target_path


def load_repository_map(
    repo_id: Optional[str] = None,
    storage_dir: Optional[Union[str, Path]] = None
) -> Optional[dict]:
    """
    Loads and parses a persisted repository map for a given repository.
    Returns None gracefully if the map does not exist or if the file is invalid/corrupted.
    """
    target_path = get_repo_map_path(repo_id, storage_dir=storage_dir)

    if not target_path.exists() or not target_path.is_file():
        return None

    try:
        with open(target_path, "r", encoding="utf-8") as f:
            content = f.read().strip()
            if not content:
                return None
            data = json.loads(content)
            if not isinstance(data, dict):
                return None
            return data
    except Exception:
        # Gracefully handle corrupted, truncated, or invalid JSON
        return None


def delete_repository_map(
    repo_id: Optional[str] = None,
    storage_dir: Optional[Union[str, Path]] = None
) -> bool:
    """
    Deletes the repository map file for a given repository.
    Returns True if a file was deleted, False if no file existed.
    """
    target_path = get_repo_map_path(repo_id, storage_dir=storage_dir)
    if target_path.exists() and target_path.is_file():
        try:
            target_path.unlink()
            return True
        except OSError:
            return False
    return False
