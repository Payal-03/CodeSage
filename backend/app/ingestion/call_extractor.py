"""
Call and import extraction for Python source code using Tree-sitter.

Extracts:
1. Structured imports (import_statement and import_from_statement) including:
   - Normal imports (import os, sys)
   - Aliased imports (import sys as s, from math import sqrt as sq)
   - From imports (from math import sqrt, sin)
   - Relative imports (from . import base, from ..utils import helper)
   - Wildcard imports (from pkg import *)
   - Multiple imports per line
2. Call expressions:
   - Enclosing scope ownership (function, async function, class method, nested function)
   - Target name (e.g. 'sqrt', 'self.method', 'cls.method', 'pkg.mod.func')
   - Call site line numbers
   - Lexical scope tracking (parameters and local variables that shadow global names)
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
from tree_sitter_language_pack import get_parser, configure, PackConfig

# Initialize local parser cache if available so parsing works offline / in sandboxes
LOCAL_PARSER_DIR = Path(__file__).resolve().parent / "parsers"
if LOCAL_PARSER_DIR.exists():
    try:
        cfg_path = str(LOCAL_PARSER_DIR).replace("\\", "/")
        configure(PackConfig.from_json(json.dumps({"cache_dir": cfg_path})))
    except Exception:
        pass


def _get_node_text(node, code: str) -> str:
    """Return UTF-8 decoded text of an AST node."""
    if not node:
        return ""
    return code[node.start_byte:node.end_byte]


def _extract_identifiers_from_pattern(node, code: str) -> List[str]:
    """Recursively extract variable names from an assignment target or binding pattern."""
    if not node:
        return []

    node_type = node.type
    if node_type == "identifier":
        return [_get_node_text(node, code)]

    names = []
    for child in node.children:
        if child.type == "identifier":
            names.append(_get_node_text(child, code))
        elif child.type in ("pattern_list", "tuple_pattern", "list_pattern", "as_pattern_target"):
            names.extend(_extract_identifiers_from_pattern(child, code))
    return names


def _extract_parameter_names(params_node, code: str) -> List[str]:
    """Extract all parameter names declared in a function's parameters node."""
    if not params_node:
        return []

    names = []
    for child in params_node.children:
        child_type = child.type
        if child_type == "identifier":
            names.append(_get_node_text(child, code))
        elif child_type == "default_parameter":
            name_node = child.child_by_field_name("name")
            if name_node:
                names.append(_get_node_text(name_node, code))
            else:
                for c in child.children:
                    if c.type == "identifier":
                        names.append(_get_node_text(c, code))
                        break
        elif child_type == "typed_default_parameter":
            name_node = child.child_by_field_name("name")
            if name_node:
                names.append(_get_node_text(name_node, code))
        elif child_type == "typed_parameter":
            for c in child.children:
                if c.type == "identifier":
                    names.append(_get_node_text(c, code))
                    break
                elif c.type in ("list_splat_pattern", "dictionary_splat_pattern"):
                    for gc in c.children:
                        if gc.type == "identifier":
                            names.append(_get_node_text(gc, code))
                            break
        elif child_type in ("list_splat_pattern", "dictionary_splat_pattern"):
            for c in child.children:
                if c.type == "identifier":
                    names.append(_get_node_text(c, code))
                    break
    return names


def _extract_local_import_names(node, code: str) -> Set[str]:
    """Extract locally bound identifier names from an import_statement or import_from_statement."""
    bound = set()
    if node.type == "import_statement":
        for name_node in node.children_by_field_name("name"):
            if name_node.type == "dotted_name":
                mod_name = _get_node_text(name_node, code)
                if mod_name:
                    bound.add(mod_name.split(".")[0])
            elif name_node.type == "aliased_import":
                alias_node = name_node.child_by_field_name("alias")
                if alias_node:
                    bound.add(_get_node_text(alias_node, code))
    elif node.type == "import_from_statement":
        for name_node in node.children_by_field_name("name"):
            if name_node.type == "dotted_name":
                sym_name = _get_node_text(name_node, code)
                if sym_name:
                    bound.add(sym_name)
            elif name_node.type == "aliased_import":
                alias_node = name_node.child_by_field_name("alias")
                if alias_node:
                    bound.add(_get_node_text(alias_node, code))
    return bound


def _extract_scope_bindings(body_node, code: str) -> Dict[str, Set[str]]:
    """
    Shallow scan of a function body block to collect:
    - locals: local variables, inner functions/classes, loop/context bindings, local imports, and walrus (:=) targets
    - globals: names declared via `global`
    - nonlocals: names declared via `nonlocal`

    Does not recurse into nested function, class, or lambda bodies.
    Comprehension loop targets are excluded from function locals (they belong to comprehension scope),
    while walrus (`:=`) targets inside comprehensions still bind in the enclosing function scope.
    """
    if not body_node:
        return {"locals": set(), "globals": set(), "nonlocals": set()}

    locals_found: Set[str] = set()
    globals_found: Set[str] = set()
    nonlocals_found: Set[str] = set()

    def scan_walrus_only(node):
        """Scan expressions (e.g. comprehensions, conditions) for walrus (:=) named_expression targets."""
        for child in node.children:
            if not child.is_named:
                continue
            if child.type in ("function_definition", "async_function_definition", "class_definition", "decorated_definition", "lambda"):
                continue
            if child.type == "named_expression":
                name_node = child.child_by_field_name("name")
                if name_node and name_node.type == "identifier":
                    locals_found.add(_get_node_text(name_node, code))
            scan_walrus_only(child)

    def scan(node):
        for child in node.children:
            if not child.is_named:
                continue

            c_type = child.type
            # Skip recursing into nested function, class, or lambda bodies
            if c_type in ("function_definition", "async_function_definition"):
                name_node = child.child_by_field_name("name")
                if name_node:
                    locals_found.add(_get_node_text(name_node, code))
                continue
            elif c_type == "class_definition":
                name_node = child.child_by_field_name("name")
                if name_node:
                    locals_found.add(_get_node_text(name_node, code))
                continue
            elif c_type == "decorated_definition":
                inner_def = child.child_by_field_name("definition")
                if inner_def:
                    name_node = inner_def.child_by_field_name("name")
                    if name_node:
                        locals_found.add(_get_node_text(name_node, code))
                continue
            elif c_type == "lambda":
                continue

            # Global and nonlocal declarations
            if c_type == "global_statement":
                for gc in child.children:
                    if gc.type == "identifier":
                        globals_found.add(_get_node_text(gc, code))
                continue
            elif c_type == "nonlocal_statement":
                for nc in child.children:
                    if nc.type == "identifier":
                        nonlocals_found.add(_get_node_text(nc, code))
                continue

            # Local imports inside function body
            if c_type in ("import_statement", "import_from_statement"):
                locals_found.update(_extract_local_import_names(child, code))
                continue

            # Assignments: left = right (also scan right-hand side for walrus :=)
            if c_type in ("assignment", "augmented_assignment", "annotated_assignment"):
                left_node = child.child_by_field_name("left")
                if left_node:
                    for name in _extract_identifiers_from_pattern(left_node, code):
                        locals_found.add(name)
                right_node = child.child_by_field_name("right")
                if right_node:
                    scan_walrus_only(right_node)

            # For statements: for var in iterable ... else:
            elif c_type == "for_statement":
                left_node = child.child_by_field_name("left")
                if left_node:
                    for name in _extract_identifiers_from_pattern(left_node, code):
                        locals_found.add(name)
                right_node = child.child_by_field_name("right")
                if right_node:
                    scan_walrus_only(right_node)
                for fc in child.children:
                    if fc.type in ("block", "else_clause"):
                        scan(fc)

            # With statements: with expr as var
            elif c_type == "with_statement":
                for item in child.children:
                    if item.type == "with_item":
                        for w_child in item.children:
                            if w_child.type in ("as_pattern", "as_pattern_target"):
                                for name in _extract_identifiers_from_pattern(w_child, code):
                                    locals_found.add(name)
                            elif w_child.type == "identifier" and w_child != item.child_by_field_name("value"):
                                locals_found.add(_get_node_text(w_child, code))
                        val_node = item.child_by_field_name("value")
                        if val_node:
                            scan_walrus_only(val_node)
                body = child.child_by_field_name("body")
                if body:
                    scan(body)

            # Try / except / else / finally
            elif c_type == "try_statement":
                for tc in child.children:
                    if tc.type == "block":
                        scan(tc)
                    elif tc.type == "except_clause":
                        for ec in tc.children:
                            if ec.type == "as_pattern":
                                for name in _extract_identifiers_from_pattern(ec, code):
                                    locals_found.add(name)
                            elif ec.type == "block":
                                scan(ec)
                    elif tc.type in ("else_clause", "finally_clause"):
                        scan(tc)

            # If / elif / else / while statements
            elif c_type in ("if_statement", "while_statement"):
                cond_node = child.child_by_field_name("condition")
                if cond_node:
                    scan_walrus_only(cond_node)
                for ic in child.children:
                    if ic.type in ("block", "elif_clause", "else_clause"):
                        scan(ic)

            elif c_type in ("elif_clause", "else_clause", "finally_clause"):
                if c_type == "elif_clause":
                    cond_node = child.child_by_field_name("condition")
                    if cond_node:
                        scan_walrus_only(cond_node)
                scan(child)

            elif c_type == "block":
                scan(child)

            else:
                # Expression statements, return statements, etc. may contain walrus (:=)
                scan_walrus_only(child)

    scan(body_node)
    # Names declared global or nonlocal are not ordinary local bindings of this scope
    locals_found -= globals_found
    locals_found -= nonlocals_found
    return {
        "locals": locals_found,
        "globals": globals_found,
        "nonlocals": nonlocals_found,
    }


def extract_structured_imports(code: str, file_path: str = "") -> List[Dict[str, Any]]:
    """
    Extract structured imports from Python code using Tree-sitter.

    Handles:
    - Normal imports: `import os, sys as s`
    - From imports: `from math import sqrt, sin as s_sin`
    - Relative imports: `from . import base`, `from ..utils import helper`
    - Wildcard imports: `from pkg import *`
    - Multiple imports per line
    """
    if not code or not code.strip():
        return []

    try:
        parser = get_parser("python")
        tree = parser.parse(bytes(code, "utf8"))
    except Exception:
        return []

    imports = []
    scope_stack: List[Dict[str, str]] = []

    def get_current_scope() -> tuple[str, str]:
        if not scope_stack:
            return "<module>", "module"
        parts = [f["name"] for f in scope_stack]
        return ".".join(parts), scope_stack[-1]["type"]

    def make_import_record(
        import_type: str,
        module: str,
        name: str,
        alias: Optional[str],
        level: int,
        is_wildcard: bool,
        start_line: int,
        end_line: int,
        raw_text: str,
        scope_name: str,
        scope_type: str,
    ) -> Dict[str, Any]:
        return {
            "import_type": import_type,
            "module": module,
            "name": name,
            "alias": alias,
            "level": level,
            "is_wildcard": is_wildcard,
            "start_line": start_line,
            "end_line": end_line,
            "raw_statement": raw_text,
            "file_path": file_path,
            "scope": scope_name,
            "scope_type": scope_type,
        }

    def process_import_node(node):
        node_type = node.type
        start_line = node.start_point[0] + 1
        end_line = node.end_point[0] + 1
        raw_text = _get_node_text(node, code).strip()
        scope_name, scope_type = get_current_scope()

        # 1. Normal import statement: import a, b as c
        if node_type == "import_statement":
            name_nodes = node.children_by_field_name("name")
            for name_node in name_nodes:
                if name_node.type == "dotted_name":
                    mod_name = _get_node_text(name_node, code)
                    imports.append(make_import_record(
                        "standard", mod_name, mod_name, None, 0, False,
                        start_line, end_line, raw_text, scope_name, scope_type
                    ))
                elif name_node.type == "aliased_import":
                    orig_node = name_node.child_by_field_name("name")
                    alias_node = name_node.child_by_field_name("alias")
                    orig_name = _get_node_text(orig_node, code) if orig_node else ""
                    alias_name = _get_node_text(alias_node, code) if alias_node else ""
                    imports.append(make_import_record(
                        "standard", orig_name, orig_name, alias_name, 0, False,
                        start_line, end_line, raw_text, scope_name, scope_type
                    ))

        # 2. From import statement: from x import y
        elif node_type == "import_from_statement":
            mod_node = node.child_by_field_name("module_name")
            level = 0
            module_name = ""

            if mod_node:
                if mod_node.type == "relative_import":
                    rel_text = _get_node_text(mod_node, code)
                    dots = 0
                    for ch in rel_text:
                        if ch == ".":
                            dots += 1
                        else:
                            break
                    level = dots
                    module_name = rel_text[dots:]
                else:
                    level = 0
                    module_name = _get_node_text(mod_node, code)

            # Check for wildcard import
            is_wildcard = any(child.type == "wildcard_import" for child in node.children)
            if is_wildcard:
                imports.append(make_import_record(
                    "from", module_name, "*", None, level, True,
                    start_line, end_line, raw_text, scope_name, scope_type
                ))
                return

            name_nodes = node.children_by_field_name("name")
            for name_node in name_nodes:
                if name_node.type == "dotted_name":
                    sym_name = _get_node_text(name_node, code)
                    imports.append(make_import_record(
                        "from", module_name, sym_name, None, level, False,
                        start_line, end_line, raw_text, scope_name, scope_type
                    ))
                elif name_node.type == "aliased_import":
                    orig_node = name_node.child_by_field_name("name")
                    alias_node = name_node.child_by_field_name("alias")
                    orig_name = _get_node_text(orig_node, code) if orig_node else ""
                    alias_name = _get_node_text(alias_node, code) if alias_node else ""
                    imports.append(make_import_record(
                        "from", module_name, orig_name, alias_name, level, False,
                        start_line, end_line, raw_text, scope_name, scope_type
                    ))

    def traverse(node):
        pushed = False
        if node.type == "class_definition":
            name_node = node.child_by_field_name("name")
            cls_name = _get_node_text(name_node, code) if name_node else "AnonymousClass"
            scope_stack.append({"type": "class", "name": cls_name})
            pushed = True
        elif node.type in ("function_definition", "async_function_definition"):
            name_node = node.child_by_field_name("name")
            fn_name = _get_node_text(name_node, code) if name_node else "anonymous"
            is_async = (
                node.type == "async_function_definition" or
                any(c.type == "async" for c in node.children)
            )
            is_method = bool(scope_stack and scope_stack[-1]["type"] == "class")
            if is_method:
                s_type = "async_method" if is_async else "method"
            else:
                s_type = "async_function" if is_async else "function"
            scope_stack.append({"type": s_type, "name": fn_name})
            pushed = True
        elif node.type in ("import_statement", "import_from_statement"):
            process_import_node(node)

        for child in node.children:
            if child.is_named:
                traverse(child)

        if pushed:
            scope_stack.pop()

    traverse(tree.root_node)
    return imports


def _format_callee_name(func_node, code: str) -> str:
    """Format the callee expression into a readable string (e.g. 'foo', 'self.bar', 'pkg.mod.func')."""
    if not func_node:
        return ""
    return _get_node_text(func_node, code).strip()


def extract_calls(code: str, file_path: str = "") -> List[Dict[str, Any]]:
    """
    Extract all call expressions from Python code using Tree-sitter.

    Tracks:
    - Enclosing caller scope:
      - Module-level calls (caller=None, scope='<module>')
      - Top-level function calls (caller='func_name', scope='function')
      - Class method calls (caller='ClassName.method_name', scope='method')
      - Async function / method calls
      - Nested function calls (caller='outer.inner', scope='function')
    - Callee information:
      - raw_callee: exact string expression (e.g. 'print', 'self.step', 'chunker.create_code_chunks')
      - callee_type: 'identifier', 'attribute', or 'complex'
      - is_method_call: True if self.X or cls.X
      - receiver: 'self', 'cls', or object expression if attribute call
      - method_name: member name if attribute call
    - Lexical scope shadowing:
      - shadowed_by_param: True if callee identifier matches an enclosing parameter
      - shadowed_by_local: True if callee identifier matches a local variable in the enclosing scope
    - Source positioning:
      - call_line: 1-indexed line of the call
      - caller_start_line / caller_end_line: line range of the enclosing function/method
    """
    if not code or not code.strip():
        return []

    try:
        parser = get_parser("python")
        tree = parser.parse(bytes(code, "utf8"))
    except Exception:
        return []

    calls = []

    # Stack holds scope dicts:
    # {
    #   'type': 'function' | 'async_function' | 'class' | 'module',
    #   'name': str,
    #   'start_line': int,
    #   'end_line': int,
    #   'params': Set[str],
    #   'locals': Set[str]
    # }
    scope_stack: List[Dict[str, Any]] = []

    def get_enclosing_caller() -> Optional[Dict[str, Any]]:
        """Return the closest enclosing function, method, or class body from the scope stack."""
        for frame in reversed(scope_stack):
            if frame["type"] in ("function", "async_function", "method", "async_method", "class"):
                return frame
        return None

    def get_full_qualified_caller_name(caller_frame: Dict[str, Any]) -> str:
        """Build qualified name taking into account classes and outer functions."""
        parts = []
        for frame in scope_stack:
            if frame["type"] in ("class", "function", "async_function", "method", "async_method"):
                parts.append(frame["name"])
        return ".".join(parts) if parts else caller_frame["name"]

    def process_call_node(node):
        func_node = node.child_by_field_name("function")
        if not func_node:
            return

        raw_callee = _format_callee_name(func_node, code)
        call_line = node.start_point[0] + 1

        callee_type = "complex"
        receiver = None
        method_name = None
        is_method_call = False

        if func_node.type == "identifier":
            callee_type = "identifier"
        elif func_node.type == "attribute":
            callee_type = "attribute"
            obj_node = func_node.child_by_field_name("object")
            attr_node = func_node.child_by_field_name("attribute")
            receiver = _get_node_text(obj_node, code) if obj_node else None
            method_name = _get_node_text(attr_node, code) if attr_node else None
            if receiver in ("self", "cls"):
                is_method_call = True

        caller_frame = get_enclosing_caller()
        if caller_frame:
            caller_name = get_full_qualified_caller_name(caller_frame)
            caller_type = caller_frame["type"]
            caller_start = caller_frame["start_line"]
            caller_end = caller_frame["end_line"]
        else:
            caller_name = "<module>"
            caller_type = "module"
            caller_start = 1
            caller_end = tree.root_node.end_point[0] + 1

        # Check lexical scope shadowing
        # Check against active scopes (from innermost to outermost)
        # Note: Do not treat 'self' or 'cls' receiver as shadowing when calling methods on self/cls
        shadowed_by_param = False
        shadowed_by_local = False
        shadowed_in_scope = None

        if callee_type == "identifier":
            target_ident = raw_callee
        elif is_method_call:
            # For self.foo() or cls.foo(), self/cls is receiver convention, not shadowing of a function name
            target_ident = None
        else:
            # For obj.method(), check if obj is shadowed locally
            target_ident = receiver.split(".")[0] if receiver else None

        if target_ident:
            for idx in range(len(scope_stack) - 1, -1, -1):
                frame = scope_stack[idx]
                if target_ident in frame.get("globals", set()):
                    # Explicitly declared `global` -> resolves to module-global scope
                    break
                if target_ident in frame.get("nonlocals", set()):
                    # `nonlocal` delegates binding resolution to an enclosing function scope
                    continue
                if target_ident in frame.get("params", set()):
                    shadowed_by_param = True
                    break
                if target_ident in frame.get("locals", set()):
                    shadowed_by_local = True
                    if frame["type"] == "lexical_expr":
                        shadowed_in_scope = frame["name"]
                    else:
                        parts = [
                            f["name"]
                            for f in scope_stack[:idx + 1]
                            if f["type"] in ("class", "function", "async_function", "method", "async_method")
                        ]
                        shadowed_in_scope = ".".join(parts) if parts else frame["name"]
                    break

        call_record = {
            "file_path": file_path,
            "caller": caller_name,
            "caller_type": caller_type,
            "caller_start_line": caller_start,
            "caller_end_line": caller_end,
            "raw_callee": raw_callee,
            "callee_type": callee_type,
            "receiver": receiver,
            "method_name": method_name,
            "is_method_call": is_method_call,
            "call_line": call_line,
            "shadowed_by_param": shadowed_by_param,
            "shadowed_by_local": shadowed_by_local,
            "shadowed_in_scope": shadowed_in_scope,
        }
        calls.append(call_record)

    def traverse(node):
        node_type = node.type

        if node_type == "class_definition":
            name_node = node.child_by_field_name("name")
            cls_name = _get_node_text(name_node, code) if name_node else "AnonymousClass"
            body_node = node.child_by_field_name("body")

            # Evaluate base classes / type args in the enclosing scope before pushing class scope
            for child in node.children:
                if child.is_named and child != body_node:
                    traverse(child)

            scope_stack.append({
                "type": "class",
                "name": cls_name,
                "start_line": node.start_point[0] + 1,
                "end_line": node.end_point[0] + 1,
                "params": set(),
                "locals": set(),
                "globals": set(),
                "nonlocals": set(),
            })
            if body_node:
                traverse(body_node)
            scope_stack.pop()
            return

        elif node_type in ("function_definition", "async_function_definition"):
            name_node = node.child_by_field_name("name")
            fn_name = _get_node_text(name_node, code) if name_node else "anonymous"

            # Check if function is async (in tree-sitter python, async def has child 'async' or node_type async_function_definition)
            is_async = (
                node_type == "async_function_definition" or
                any(c.type == "async" for c in node.children)
            )

            # Determine if this function is a class method
            is_method = bool(scope_stack and scope_stack[-1]["type"] == "class")
            if is_method:
                frame_type = "async_method" if is_async else "method"
            else:
                frame_type = "async_function" if is_async else "function"

            params_node = node.child_by_field_name("parameters")
            params = set(_extract_parameter_names(params_node, code))

            body_node = node.child_by_field_name("body")
            bindings = _extract_scope_bindings(body_node, code)

            # Default argument expressions and return annotations are evaluated in the enclosing scope
            for child in node.children:
                if child.is_named and child != body_node:
                    traverse(child)

            scope_stack.append({
                "type": frame_type,
                "name": fn_name,
                "start_line": node.start_point[0] + 1,
                "end_line": node.end_point[0] + 1,
                "params": params,
                "locals": bindings["locals"],
                "globals": bindings["globals"],
                "nonlocals": bindings["nonlocals"],
            })
            if body_node:
                traverse(body_node)
            scope_stack.pop()
            return

        elif node_type == "lambda":
            params_node = node.child_by_field_name("parameters")
            body_node = node.child_by_field_name("body")
            params = set(_extract_parameter_names(params_node, code))

            # Lambda default parameter values are evaluated in the enclosing scope
            if params_node:
                traverse(params_node)

            scope_stack.append({
                "type": "lexical_expr",
                "name": "<lambda>",
                "start_line": node.start_point[0] + 1,
                "end_line": node.end_point[0] + 1,
                "params": params,
                "locals": set(),
                "globals": set(),
                "nonlocals": set(),
            })
            if body_node:
                traverse(body_node)
            scope_stack.pop()
            return

        elif node_type in (
            "list_comprehension",
            "set_comprehension",
            "dictionary_comprehension",
            "generator_expression",
        ):
            for_clauses = [c for c in node.children if c.type == "for_in_clause"]
            comp_locals: Set[str] = set()
            for fc in for_clauses:
                left_node = fc.child_by_field_name("left")
                if left_node:
                    comp_locals.update(_extract_identifiers_from_pattern(left_node, code))

            # Outermost for_in_clause iterable is evaluated in the enclosing scope
            first_fc = for_clauses[0] if for_clauses else None
            if first_fc is not None:
                first_right = first_fc.child_by_field_name("right")
                if first_right:
                    traverse(first_right)

            scope_stack.append({
                "type": "lexical_expr",
                "name": "<comprehension>",
                "start_line": node.start_point[0] + 1,
                "end_line": node.end_point[0] + 1,
                "params": set(),
                "locals": comp_locals,
                "globals": set(),
                "nonlocals": set(),
            })
            for child in node.children:
                if not child.is_named:
                    continue
                if child == first_fc:
                    # First for_in_clause's right iterable was already traversed in enclosing scope
                    continue
                traverse(child)
            scope_stack.pop()
            return

        elif node_type == "call":
            process_call_node(node)

        # Recurse through children
        for child in node.children:
            if child.is_named:
                traverse(child)

    traverse(tree.root_node)
    return calls


def extract_calls_and_imports(code: str, file_path: str = "") -> Dict[str, Any]:
    """
    Combined convenience extractor for a Python file.
    Returns:
    {
        "file_path": str,
        "imports": List[Dict],
        "calls": List[Dict]
    }
    """
    return {
        "file_path": file_path,
        "imports": extract_structured_imports(code, file_path=file_path),
        "calls": extract_calls(code, file_path=file_path)
    }
