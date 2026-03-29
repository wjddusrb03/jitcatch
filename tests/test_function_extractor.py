"""Comprehensive tests for function extractor — Tree-sitter + regex fallback."""

import textwrap
from pathlib import Path
from unittest.mock import patch

import pytest

from jitcatch.models import FileChange, Language
from jitcatch.parsers.function_extractor import (
    extract_functions,
    _extract_imports,
    _extract_with_regex,
    _find_brace_func_end,
    _find_python_func_end,
    _get_context,
)


# ══════════════════════════════════════════════════════════════════
# Helper to create test files
# ══════════════════════════════════════════════════════════════════

PYTHON_SOURCE = textwrap.dedent("""\
    import os
    from pathlib import Path

    def calculate(a, b):
        \"\"\"Add two numbers.\"\"\"
        return a + b

    def validate(x):
        if x < 0:
            raise ValueError("negative")
        return True

    async def fetch_data(url):
        return await get(url)

    class MyClass:
        def method(self):
            pass
""")

JS_SOURCE = textwrap.dedent("""\
    import { useState } from 'react';
    const axios = require('axios');

    function greet(name) {
        return `Hello, ${name}!`;
    }

    const add = (a, b) => {
        return a + b;
    };

    const subtract = (a, b) => a - b;

    class Calculator {
        multiply(a, b) {
            return a * b;
        }
    }
""")


# ══════════════════════════════════════════════════════════════════
# extract_functions (integration)
# ══════════════════════════════════════════════════════════════════

class TestExtractFunctions:
    def test_python_functions(self, tmp_path):
        f = tmp_path / "calc.py"
        f.write_text(PYTHON_SOURCE)

        change = FileChange(
            path="calc.py",
            language=Language.PYTHON,
            added_lines=[(6, "    return a + b + 1")],  # Line in calculate()
        )
        funcs = extract_functions([change], str(tmp_path))
        assert len(funcs) >= 1
        names = [fn.name for fn in funcs]
        assert "calculate" in names

    def test_python_no_matching_function(self, tmp_path):
        f = tmp_path / "calc.py"
        f.write_text(PYTHON_SOURCE)

        change = FileChange(
            path="calc.py",
            language=Language.PYTHON,
            added_lines=[(1, "import sys")],  # Line outside any function
        )
        funcs = extract_functions([change], str(tmp_path))
        # Line 1 is import, not inside a function
        assert len(funcs) == 0

    def test_javascript_functions(self, tmp_path):
        f = tmp_path / "app.js"
        f.write_text(JS_SOURCE)

        change = FileChange(
            path="app.js",
            language=Language.JAVASCRIPT,
            added_lines=[(5, '    return `Hello, ${name}!`;')],
        )
        funcs = extract_functions([change], str(tmp_path))
        assert len(funcs) >= 1

    def test_file_not_found(self, tmp_path):
        change = FileChange(
            path="nonexistent.py",
            language=Language.PYTHON,
            added_lines=[(1, "x")],
        )
        funcs = extract_functions([change], str(tmp_path))
        assert funcs == []

    def test_no_language(self, tmp_path):
        change = FileChange(path="file.txt", language=None, added_lines=[(1, "x")])
        funcs = extract_functions([change], str(tmp_path))
        assert funcs == []

    def test_empty_changes(self, tmp_path):
        assert extract_functions([], str(tmp_path)) == []

    def test_treesitter_fallback_to_regex(self, tmp_path):
        """If tree-sitter fails, should fall back to regex extraction."""
        f = tmp_path / "mod.py"
        f.write_text("def foo():\n    return 1\n")

        change = FileChange(
            path="mod.py",
            language=Language.PYTHON,
            added_lines=[(2, "    return 1")],
        )

        # Mock tree-sitter to fail
        with patch(
            "jitcatch.parsers.function_extractor._extract_with_treesitter",
            side_effect=Exception("Tree-sitter unavailable"),
        ):
            funcs = extract_functions([change], str(tmp_path))
            assert len(funcs) >= 1
            assert funcs[0].name == "foo"


# ══════════════════════════════════════════════════════════════════
# Python function boundary detection
# ══════════════════════════════════════════════════════════════════

class TestFindPythonFuncEnd:
    def test_simple_function(self):
        lines = [
            "def foo():",
            "    return 1",
            "",
            "def bar():",
        ]
        assert _find_python_func_end(lines, 0, 0) == 3

    def test_nested_indent(self):
        lines = [
            "def foo():",
            "    if True:",
            "        return 1",
            "    return 2",
            "",
            "x = 1",
        ]
        assert _find_python_func_end(lines, 0, 0) == 5

    def test_function_at_end_of_file(self):
        lines = [
            "def last():",
            "    return 42",
        ]
        assert _find_python_func_end(lines, 0, 0) == 2

    def test_indented_method(self):
        lines = [
            "class Foo:",
            "    def method(self):",
            "        return 1",
            "    def other(self):",
        ]
        assert _find_python_func_end(lines, 1, 4) == 3

    def test_empty_lines_between(self):
        lines = [
            "def foo():",
            "    x = 1",
            "",
            "",
            "    return x",
            "",
            "y = 2",
        ]
        assert _find_python_func_end(lines, 0, 0) == 6


# ══════════════════════════════════════════════════════════════════
# JS/TS brace function boundary detection
# ══════════════════════════════════════════════════════════════════

class TestFindBraceFuncEnd:
    def test_simple_function(self):
        lines = [
            "function foo() {",
            "    return 1;",
            "}",
        ]
        assert _find_brace_func_end(lines, 0) == 3

    def test_nested_braces(self):
        lines = [
            "function foo() {",
            "    if (true) {",
            "        return 1;",
            "    }",
            "    return 2;",
            "}",
        ]
        assert _find_brace_func_end(lines, 0) == 6

    def test_no_closing_brace(self):
        lines = [
            "function broken() {",
            "    return 1;",
        ]
        # Should return len(lines) as fallback
        assert _find_brace_func_end(lines, 0) == 2

    def test_arrow_function(self):
        lines = [
            "const add = (a, b) => {",
            "    return a + b;",
            "};",
        ]
        assert _find_brace_func_end(lines, 0) == 3

    def test_deeply_nested(self):
        lines = [
            "function deep() {",
            "    if (a) {",
            "        if (b) {",
            "            if (c) {",
            "                return 1;",
            "            }",
            "        }",
            "    }",
            "}",
        ]
        assert _find_brace_func_end(lines, 0) == 9


# ══════════════════════════════════════════════════════════════════
# Import extraction
# ══════════════════════════════════════════════════════════════════

class TestExtractImports:
    def test_python_imports(self):
        source = "import os\nfrom pathlib import Path\n\ndef foo():\n    pass"
        result = _extract_imports(source, Language.PYTHON)
        assert "import os" in result
        assert "from pathlib import Path" in result

    def test_python_no_imports(self):
        result = _extract_imports("def foo():\n    pass", Language.PYTHON)
        assert result == ""

    def test_js_require(self):
        source = "const fs = require('fs');\nconst x = 1;"
        result = _extract_imports(source, Language.JAVASCRIPT)
        assert "require('fs')" in result

    def test_js_import(self):
        source = "import React from 'react';\nimport { useState } from 'react';"
        result = _extract_imports(source, Language.JAVASCRIPT)
        assert "import React from 'react'" in result

    def test_ts_imports_same_as_js(self):
        source = "import { Component } from '@angular/core';"
        result = _extract_imports(source, Language.TYPESCRIPT)
        assert "Component" in result


# ══════════════════════════════════════════════════════════════════
# Context extraction
# ══════════════════════════════════════════════════════════════════

class TestGetContext:
    def test_basic_context(self):
        lines = [f"line {i}" for i in range(20)]
        ctx = _get_context(lines, 10, 12, window=3)
        assert "line 7" in ctx or "line 8" in ctx  # Before
        assert "line 12" in ctx or "line 13" in ctx  # After

    def test_start_of_file(self):
        lines = ["a", "b", "c", "d", "e"]
        ctx = _get_context(lines, 1, 2, window=5)
        # Should not crash with negative index
        assert isinstance(ctx, str)

    def test_end_of_file(self):
        lines = ["a", "b", "c", "d", "e"]
        ctx = _get_context(lines, 4, 5, window=5)
        assert isinstance(ctx, str)

    def test_empty_lines(self):
        ctx = _get_context([], 0, 0, window=5)
        assert ctx == ""
