"""
Unit tests for Milestone 4.3A: Tree-Sitter Call & Import Extractor.

Verifies:
- Simple function calls
- Nested calls
- Calls inside async functions
- Calls inside class methods
- self.method() and cls.method() extraction
- Calls inside nested functions
- Calls with arguments/parameters that shadow global names
- Normal imports: `import module`
- Aliased imports: `import module as alias`
- From imports: `from module import symbol`
- From aliased imports: `from module import symbol as alias`
- Relative imports: `from . import base`, `from ..utils import helper`
- Wildcard imports: `from pkg import *`
- Multiple imports on one line: `import a, b as c`
- Accurate caller and call-site line numbers
- Empty and malformed Python input
"""

import unittest
from app.ingestion.call_extractor import (
    extract_calls,
    extract_structured_imports,
    extract_calls_and_imports,
)


class TestMilestone43ACallExtractor(unittest.TestCase):

    def test_01_simple_function_calls(self):
        code = """
def greet(name):
    print("Hello", name)
    return format_name(name)
"""
        calls = extract_calls(code, file_path="app/greet.py")
        self.assertEqual(len(calls), 2)

        call_names = [c["raw_callee"] for c in calls]
        self.assertIn("print", call_names)
        self.assertIn("format_name", call_names)

        for c in calls:
            self.assertEqual(c["caller"], "greet")
            self.assertEqual(c["caller_type"], "function")
            self.assertEqual(c["file_path"], "app/greet.py")

    def test_02_nested_calls(self):
        code = """
def process():
    return outer(inner(get_data()))
"""
        calls = extract_calls(code)
        self.assertEqual(len(calls), 3)

        callees = [c["raw_callee"] for c in calls]
        self.assertIn("outer", callees)
        self.assertIn("inner", callees)
        self.assertIn("get_data", callees)

        for c in calls:
            self.assertEqual(c["caller"], "process")

    def test_03_calls_inside_async_functions(self):
        code = """
async def fetch_user(user_id):
    data = await api_call(user_id)
    return parse_response(data)
"""
        calls = extract_calls(code)
        self.assertEqual(len(calls), 2)
        callees = [c["raw_callee"] for c in calls]
        self.assertIn("api_call", callees)
        self.assertIn("parse_response", callees)

        for c in calls:
            self.assertEqual(c["caller"], "fetch_user")
            self.assertEqual(c["caller_type"], "async_function")

    def test_04_calls_inside_class_methods(self):
        code = """
class DataPipeline:
    def execute(self, records):
        cleaned = self.clean(records)
        return transform(cleaned)
"""
        calls = extract_calls(code)
        self.assertEqual(len(calls), 2)

        self_clean = next(c for c in calls if c["raw_callee"] == "self.clean")
        self.assertEqual(self_clean["caller"], "DataPipeline.execute")
        self.assertEqual(self_clean["caller_type"], "method")
        self.assertTrue(self_clean["is_method_call"])
        self.assertEqual(self_clean["receiver"], "self")
        self.assertEqual(self_clean["method_name"], "clean")

        transform_call = next(c for c in calls if c["raw_callee"] == "transform")
        self.assertEqual(transform_call["caller"], "DataPipeline.execute")
        self.assertFalse(transform_call["is_method_call"])

    def test_05_self_and_cls_method_calls(self):
        code = """
class Factory:
    @classmethod
    def create(cls, kind):
        return cls._instantiate(kind)

    def run(self):
        self._step()
"""
        calls = extract_calls(code)
        self.assertEqual(len(calls), 2)

        cls_call = next(c for c in calls if c["raw_callee"] == "cls._instantiate")
        self.assertTrue(cls_call["is_method_call"])
        self.assertEqual(cls_call["receiver"], "cls")
        self.assertEqual(cls_call["method_name"], "_instantiate")
        self.assertFalse(cls_call["shadowed_by_param"])

        self_call = next(c for c in calls if c["raw_callee"] == "self._step")
        self.assertTrue(self_call["is_method_call"])
        self.assertEqual(self_call["receiver"], "self")
        self.assertEqual(self_call["method_name"], "_step")
        self.assertFalse(self_call["shadowed_by_param"])

    def test_06_calls_inside_nested_functions(self):
        code = """
def outer():
    def inner():
        helper_call()
    inner()
"""
        calls = extract_calls(code)
        self.assertEqual(len(calls), 2)

        helper = next(c for c in calls if c["raw_callee"] == "helper_call")
        self.assertEqual(helper["caller"], "outer.inner")
        self.assertEqual(helper["caller_type"], "function")

        inner_call = next(c for c in calls if c["raw_callee"] == "inner")
        self.assertEqual(inner_call["caller"], "outer")
        self.assertTrue(inner_call["shadowed_by_local"])

    def test_07_lexical_scope_shadowing_by_parameters_and_locals(self):
        code = """
def compute(format_name, extra=1):
    format_name(extra)
    local_func = get_func()
    local_func()
"""
        calls = extract_calls(code)
        self.assertEqual(len(calls), 3)

        fmt_call = next(c for c in calls if c["raw_callee"] == "format_name")
        self.assertTrue(fmt_call["shadowed_by_param"])
        self.assertFalse(fmt_call["shadowed_by_local"])

        get_call = next(c for c in calls if c["raw_callee"] == "get_func")
        self.assertFalse(get_call["shadowed_by_param"])
        self.assertFalse(get_call["shadowed_by_local"])

        loc_call = next(c for c in calls if c["raw_callee"] == "local_func")
        self.assertFalse(loc_call["shadowed_by_param"])
        self.assertTrue(loc_call["shadowed_by_local"])

    def test_08_standard_and_aliased_imports(self):
        code = """
import os
import sys as system
import a.b.c as my_c
"""
        imports = extract_structured_imports(code, file_path="backend/app.py")
        self.assertEqual(len(imports), 3)

        os_imp = imports[0]
        self.assertEqual(os_imp["import_type"], "standard")
        self.assertEqual(os_imp["module"], "os")
        self.assertEqual(os_imp["name"], "os")
        self.assertIsNone(os_imp["alias"])
        self.assertEqual(os_imp["level"], 0)

        sys_imp = imports[1]
        self.assertEqual(sys_imp["import_type"], "standard")
        self.assertEqual(sys_imp["module"], "sys")
        self.assertEqual(sys_imp["alias"], "system")

        c_imp = imports[2]
        self.assertEqual(c_imp["module"], "a.b.c")
        self.assertEqual(c_imp["alias"], "my_c")

    def test_09_from_imports_and_aliases(self):
        code = """
from math import sqrt, sin as s_sin
"""
        imports = extract_structured_imports(code)
        self.assertEqual(len(imports), 2)

        sqrt_imp = next(i for i in imports if i["name"] == "sqrt")
        self.assertEqual(sqrt_imp["import_type"], "from")
        self.assertEqual(sqrt_imp["module"], "math")
        self.assertIsNone(sqrt_imp["alias"])
        self.assertEqual(sqrt_imp["level"], 0)

        sin_imp = next(i for i in imports if i["name"] == "sin")
        self.assertEqual(sin_imp["module"], "math")
        self.assertEqual(sin_imp["alias"], "s_sin")

    def test_10_relative_imports(self):
        code = """
from . import base
from ..utils import helper
from ...core.config import settings as cfg
"""
        imports = extract_structured_imports(code)
        self.assertEqual(len(imports), 3)

        base_imp = imports[0]
        self.assertEqual(base_imp["import_type"], "from")
        self.assertEqual(base_imp["level"], 1)
        self.assertEqual(base_imp["name"], "base")

        utils_imp = imports[1]
        self.assertEqual(utils_imp["level"], 2)
        self.assertEqual(utils_imp["module"], "utils")
        self.assertEqual(utils_imp["name"], "helper")

        core_imp = imports[2]
        self.assertEqual(core_imp["level"], 3)
        self.assertEqual(core_imp["module"], "core.config")
        self.assertEqual(core_imp["name"], "settings")
        self.assertEqual(core_imp["alias"], "cfg")

    def test_11_wildcard_imports(self):
        code = """
from package.submod import *
from .local import *
"""
        imports = extract_structured_imports(code)
        self.assertEqual(len(imports), 2)

        for imp in imports:
            self.assertTrue(imp["is_wildcard"])
            self.assertEqual(imp["name"], "*")

        self.assertEqual(imports[0]["module"], "package.submod")
        self.assertEqual(imports[0]["level"], 0)
        self.assertEqual(imports[1]["module"], "local")
        self.assertEqual(imports[1]["level"], 1)

    def test_12_multiple_imports_on_one_line(self):
        code = """
import os, sys as s, json
from typing import Dict, List as L, Optional
"""
        imports = extract_structured_imports(code)
        self.assertEqual(len(imports), 6)

        std_names = [i["name"] for i in imports if i["import_type"] == "standard"]
        self.assertEqual(std_names, ["os", "sys", "json"])

        from_names = [i["name"] for i in imports if i["import_type"] == "from"]
        self.assertEqual(from_names, ["Dict", "List", "Optional"])

        list_imp = next(i for i in imports if i["name"] == "List")
        self.assertEqual(list_imp["alias"], "L")

    def test_13_accurate_caller_and_callsite_lines(self):
        code = (
            "\n"                     # Line 1
            "def calculate(x):\n"    # Line 2
            "    a = step_one(x)\n"  # Line 3
            "    b = step_two(a)\n"  # Line 4
            "    return b\n"         # Line 5
        )
        calls = extract_calls(code)
        self.assertEqual(len(calls), 2)

        c1 = next(c for c in calls if c["raw_callee"] == "step_one")
        self.assertEqual(c1["caller_start_line"], 2)
        self.assertEqual(c1["caller_end_line"], 5)
        self.assertEqual(c1["call_line"], 3)

        c2 = next(c for c in calls if c["raw_callee"] == "step_two")
        self.assertEqual(c2["caller_start_line"], 2)
        self.assertEqual(c2["caller_end_line"], 5)
        self.assertEqual(c2["call_line"], 4)

    def test_14_module_level_calls(self):
        code = """
import logging

logging.basicConfig(level=logging.INFO)
print("Initialized")
"""
        calls = extract_calls(code)
        self.assertEqual(len(calls), 2)
        for c in calls:
            self.assertEqual(c["caller"], "<module>")
            self.assertEqual(c["caller_type"], "module")

    def test_15_empty_and_malformed_input(self):
        # Empty
        res_empty = extract_calls_and_imports("")
        self.assertEqual(res_empty["imports"], [])
        self.assertEqual(res_empty["calls"], [])

        # Whitespace
        res_ws = extract_calls_and_imports("   \n\t  ")
        self.assertEqual(res_ws["imports"], [])
        self.assertEqual(res_ws["calls"], [])

        # Malformed Python (syntax error)
        malformed = """
def broken(
    import os
    call(
"""
        res_malformed = extract_calls_and_imports(malformed)
        # Tree-sitter is resilient and recovers error nodes without crashing
        self.assertIsInstance(res_malformed["imports"], list)
        self.assertIsInstance(res_malformed["calls"], list)

    def test_16_async_method_caller_attribution(self):
        code = """
class AsyncService:
    async def fetch(self, item_id):
        res = await self._load(item_id)
        return normalize(res)
"""
        calls = extract_calls(code)
        self.assertEqual(len(calls), 2)

        for c in calls:
            self.assertEqual(c["caller"], "AsyncService.fetch")
            self.assertEqual(c["caller_type"], "async_method")

        self_load = next(c for c in calls if c["raw_callee"] == "self._load")
        self.assertTrue(self_load["is_method_call"])
        self.assertEqual(self_load["receiver"], "self")
        self.assertEqual(self_load["method_name"], "_load")

    def test_17_default_args_return_annotations_and_decorators(self):
        code = """
@dec(make_dec())
def target(x=default_fn()) -> return_type_fn():
    body_fn()
"""
        calls = extract_calls(code)
        self.assertEqual(len(calls), 5)

        by_name = {c["raw_callee"]: c for c in calls}
        for enclosing_call in ("dec", "make_dec", "default_fn", "return_type_fn"):
            self.assertEqual(by_name[enclosing_call]["caller"], "<module>")
            self.assertEqual(by_name[enclosing_call]["caller_type"], "module")

        self.assertEqual(by_name["body_fn"]["caller"], "target")
        self.assertEqual(by_name["body_fn"]["caller_type"], "function")

    def test_18_assignments_in_elif_else_and_finally_after_call(self):
        code = """
def workflow(flag):
    from_elif()
    from_else()
    from_finally()
    if flag == 1:
        pass
    elif flag == 2:
        from_elif = lambda: None
    else:
        from_else = lambda: None
    try:
        pass
    finally:
        from_finally = lambda: None
"""
        calls = extract_calls(code)
        self.assertEqual(len(calls), 3)
        for c in calls:
            self.assertTrue(c["shadowed_by_local"], f"Expected {c['raw_callee']} to be shadowed")
            self.assertFalse(c["shadowed_by_param"])

    def test_19_global_and_nonlocal_declarations(self):
        code = """
def outer():
    nonlocal_fn = lambda: None
    def inner():
        global global_fn
        nonlocal nonlocal_fn
        global_fn = make_global()
        global_fn()
        nonlocal_fn = make_nonlocal()
        nonlocal_fn()
"""
        calls = extract_calls(code)
        by_name = {c["raw_callee"]: c for c in calls}

        # `global global_fn` resolves to module-global scope, not local
        self.assertFalse(by_name["global_fn"]["shadowed_by_local"])
        self.assertFalse(by_name["global_fn"]["shadowed_by_param"])

        # `nonlocal nonlocal_fn` delegates to outer()'s local binding
        self.assertTrue(by_name["nonlocal_fn"]["shadowed_by_local"])
        self.assertEqual(by_name["nonlocal_fn"]["caller"], "outer.inner")

    def test_20_lambda_and_comprehension_scopes(self):
        code = """
def run(items):
    outer_iter = [comp_fn() for comp_fn in get_items(items)]
    fn_val = (lambda lfn: lfn())(items)
    comp_fn()
    lfn()
"""
        calls = extract_calls(code)

        # Preserve caller ownership for calls inside lambda and comprehension
        for c in calls:
            self.assertEqual(c["caller"], "run")
            self.assertEqual(c["caller_type"], "function")

        comp_call = next(c for c in calls if c["raw_callee"] == "comp_fn" and c["call_line"] == 3)
        self.assertTrue(comp_call["shadowed_by_local"])

        # Outer iterable is evaluated in enclosing scope (not shadowed by comp_fn)
        get_items_call = next(c for c in calls if c["raw_callee"] == "get_items")
        self.assertFalse(get_items_call["shadowed_by_local"])

        # Lambda parameter shadows inside lambda body
        lambda_inner = next(c for c in calls if c["raw_callee"] == "lfn" and c["call_line"] == 4)
        self.assertTrue(lambda_inner["shadowed_by_param"])

        # Comprehension target and lambda parameter do NOT leak outside
        comp_outside = next(c for c in calls if c["raw_callee"] == "comp_fn" and c["call_line"] == 5)
        self.assertFalse(comp_outside["shadowed_by_local"])
        lfn_outside = next(c for c in calls if c["raw_callee"] == "lfn" and c["call_line"] == 6)
        self.assertFalse(lfn_outside["shadowed_by_param"])

    def test_21_local_imports_and_walrus_assignments(self):
        code = """
def execute(items):
    import json
    from math import sqrt as local_sqrt
    json.dumps(items)
    local_sqrt(4)
    if (walrus_fn := get_handler()):
        walrus_fn()
"""
        calls = extract_calls(code)
        by_name = {c["raw_callee"]: c for c in calls}

        self.assertTrue(by_name["json.dumps"]["shadowed_by_local"])
        self.assertTrue(by_name["local_sqrt"]["shadowed_by_local"])
        self.assertTrue(by_name["walrus_fn"]["shadowed_by_local"])
        self.assertFalse(by_name["get_handler"]["shadowed_by_local"])

    def test_22_class_body_calls_and_chained_attributes(self):
        code = """
class Service(build_base()):
    config = load_class_config()

    def handle(self):
        self.helper()
        cls.helper()
        module.helper()
        get_service().helper()
        self.service.helper()
"""
        calls = extract_calls(code)

        # Base class expression is evaluated in enclosing module scope
        base_call = next(c for c in calls if c["raw_callee"] == "build_base")
        self.assertEqual(base_call["caller"], "<module>")
        self.assertEqual(base_call["caller_type"], "module")

        # Direct class-body call is attributed to class scope
        cls_body_call = next(c for c in calls if c["raw_callee"] == "load_class_config")
        self.assertEqual(cls_body_call["caller"], "Service")
        self.assertEqual(cls_body_call["caller_type"], "class")

        # Chained attribute expressions inside method
        self_helper = next(c for c in calls if c["raw_callee"] == "self.helper")
        self.assertTrue(self_helper["is_method_call"])
        self.assertEqual(self_helper["receiver"], "self")
        self.assertEqual(self_helper["method_name"], "helper")

        cls_helper = next(c for c in calls if c["raw_callee"] == "cls.helper")
        self.assertTrue(cls_helper["is_method_call"])
        self.assertEqual(cls_helper["receiver"], "cls")

        mod_helper = next(c for c in calls if c["raw_callee"] == "module.helper")
        self.assertFalse(mod_helper["is_method_call"])
        self.assertEqual(mod_helper["receiver"], "module")
        self.assertEqual(mod_helper["method_name"], "helper")

        chained_call = next(c for c in calls if c["raw_callee"] == "get_service().helper")
        self.assertFalse(chained_call["is_method_call"])
        self.assertEqual(chained_call["receiver"], "get_service()")
        self.assertEqual(chained_call["method_name"], "helper")

        nested_attr = next(c for c in calls if c["raw_callee"] == "self.service.helper")
        self.assertFalse(nested_attr["is_method_call"])
        self.assertEqual(nested_attr["receiver"], "self.service")
        self.assertEqual(nested_attr["method_name"], "helper")

    def test_23_nested_function_closure_lookup(self):
        code = """
def outer(param_fn):
    local_fn = lambda: None
    def inner():
        param_fn()
        local_fn()
        global_fn()
"""
        calls = extract_calls(code)
        by_name = {c["raw_callee"]: c for c in calls}

        self.assertEqual(by_name["param_fn"]["caller"], "outer.inner")
        self.assertTrue(by_name["param_fn"]["shadowed_by_param"])
        self.assertFalse(by_name["param_fn"]["shadowed_by_local"])

        self.assertTrue(by_name["local_fn"]["shadowed_by_local"])
        self.assertFalse(by_name["local_fn"]["shadowed_by_param"])

        self.assertFalse(by_name["global_fn"]["shadowed_by_local"])
        self.assertFalse(by_name["global_fn"]["shadowed_by_param"])


if __name__ == "__main__":
    unittest.main()
