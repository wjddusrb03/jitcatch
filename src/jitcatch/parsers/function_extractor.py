"""Extract changed functions from file changes using Tree-sitter AST parsing."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ..models import FileChange, FunctionChange, Language

logger = logging.getLogger(__name__)


def extract_functions(
    changes: list[FileChange],
    repo_path: str,
) -> list[FunctionChange]:
    """Extract changed functions from file changes.

    Uses Tree-sitter for AST-based function boundary detection.
    Falls back to regex-based extraction if Tree-sitter is unavailable.
    """
    functions: list[FunctionChange] = []

    for change in changes:
        if not change.language:
            continue

        file_path = Path(repo_path) / change.path
        if not file_path.exists():
            logger.warning(f"File not found: {file_path}")
            continue

        try:
            source = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            logger.warning(f"Cannot read {file_path}: {e}")
            continue

        # Get old source from git if available
        old_source = _get_old_source(repo_path, change.path)

        changed_line_numbers = {ln for ln, _ in change.added_lines}

        try:
            funcs = _extract_with_treesitter(
                source, old_source, change, changed_line_numbers, repo_path
            )
        except Exception as e:
            logger.debug(f"Tree-sitter failed for {change.path}: {e}, using regex")
            funcs = _extract_with_regex(
                source, old_source, change, changed_line_numbers
            )

        functions.extend(funcs)

    logger.info(f"Extracted {len(functions)} changed functions")
    return functions


def _get_old_source(repo_path: str, file_path: str) -> str:
    """Get the old version of a file from git HEAD~1."""
    import subprocess

    try:
        result = subprocess.run(
            ["git", "show", f"HEAD~1:{file_path}"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return result.stdout
    except Exception:
        pass
    return ""


def _extract_with_treesitter(
    source: str,
    old_source: str,
    change: FileChange,
    changed_lines: set[int],
    repo_path: str,
) -> list[FunctionChange]:
    """Extract functions using Tree-sitter AST parsing."""
    import tree_sitter

    lang = change.language
    assert lang is not None

    if lang == Language.PYTHON:
        import tree_sitter_python as ts_python
        ts_lang = tree_sitter.Language(ts_python.language())
        func_query = "(function_definition name: (identifier) @name) @func"
    elif lang in (Language.JAVASCRIPT, Language.TYPESCRIPT):
        import tree_sitter_javascript as ts_js
        ts_lang = tree_sitter.Language(ts_js.language())
        func_query = """[
            (function_declaration name: (identifier) @name) @func
            (arrow_function) @func
            (method_definition name: (property_identifier) @name) @func
        ]"""
    else:
        return []

    parser = tree_sitter.Parser(ts_lang)
    tree = parser.parse(source.encode("utf-8"))

    functions: list[FunctionChange] = []
    source_lines = source.splitlines()

    # Find all function nodes
    for node in _walk_tree(tree.root_node):
        if not _is_function_node(node, lang):
            continue

        start_line = node.start_point[0] + 1  # 1-indexed
        end_line = node.end_point[0] + 1

        # Check if any changed line falls within this function
        if not changed_lines.intersection(range(start_line, end_line + 1)):
            continue

        func_name = _get_function_name(node, lang)
        if not func_name:
            func_name = f"anonymous_{start_line}"

        func_source = "\n".join(source_lines[start_line - 1 : end_line])

        # Get old function source
        old_func_source = _find_old_function(old_source, func_name, lang)

        # Get imports and surrounding context
        imports = _extract_imports(source, lang)
        context = _get_context(source_lines, start_line, end_line)

        functions.append(
            FunctionChange(
                name=func_name,
                file_path=change.path,
                language=lang,
                start_line=start_line,
                end_line=end_line,
                old_source=old_func_source,
                new_source=func_source,
                context=context,
                imports=imports,
            )
        )

    return functions


def _extract_with_regex(
    source: str,
    old_source: str,
    change: FileChange,
    changed_lines: set[int],
) -> list[FunctionChange]:
    """Fallback: extract functions using regex patterns."""
    import re

    lang = change.language
    assert lang is not None

    if lang == Language.PYTHON:
        pattern = re.compile(
            r"^([ \t]*)(?:async\s+)?def\s+(\w+)\s*\(", re.MULTILINE
        )
    else:
        pattern = re.compile(
            r"^[ \t]*(?:export\s+)?(?:async\s+)?(?:function\s+(\w+)|(?:const|let|var)\s+(\w+)\s*=)",
            re.MULTILINE,
        )

    source_lines = source.splitlines()
    functions: list[FunctionChange] = []

    for match in pattern.finditer(source):
        line_num = source[:match.start()].count("\n") + 1
        indent = len(match.group(1)) if match.group(1) else 0

        if lang == Language.PYTHON:
            func_name = match.group(2)
            end_line = _find_python_func_end(source_lines, line_num - 1, indent)
        else:
            func_name = match.group(1) or match.group(2) or f"anonymous_{line_num}"
            end_line = _find_brace_func_end(source_lines, line_num - 1)

        if not changed_lines.intersection(range(line_num, end_line + 1)):
            continue

        func_source = "\n".join(source_lines[line_num - 1 : end_line])
        old_func_source = _find_old_function(old_source, func_name, lang)
        imports = _extract_imports(source, lang)

        functions.append(
            FunctionChange(
                name=func_name,
                file_path=change.path,
                language=lang,
                start_line=line_num,
                end_line=end_line,
                old_source=old_func_source,
                new_source=func_source,
                imports=imports,
            )
        )

    return functions


def _walk_tree(node: Any) -> list[Any]:
    """Walk tree-sitter AST and collect all nodes."""
    nodes = [node]
    for child in node.children:
        nodes.extend(_walk_tree(child))
    return nodes


def _is_function_node(node: Any, lang: Language) -> bool:
    """Check if a tree-sitter node is a function definition."""
    if lang == Language.PYTHON:
        return node.type in ("function_definition",)
    return node.type in (
        "function_declaration",
        "arrow_function",
        "method_definition",
    )


def _get_function_name(node: Any, lang: Language) -> str | None:
    """Extract function name from a tree-sitter node."""
    for child in node.children:
        if child.type in ("identifier", "property_identifier"):
            return child.text.decode("utf-8") if isinstance(child.text, bytes) else child.text
    return None


def _find_old_function(old_source: str, func_name: str, lang: Language) -> str:
    """Find a function in old source by name using regex."""
    if not old_source:
        return ""

    import re

    if lang == Language.PYTHON:
        pattern = re.compile(
            rf"^([ \t]*)(?:async\s+)?def\s+{re.escape(func_name)}\s*\(",
            re.MULTILINE,
        )
    else:
        pattern = re.compile(
            rf"(?:function\s+{re.escape(func_name)}|(?:const|let|var)\s+{re.escape(func_name)}\s*=)",
            re.MULTILINE,
        )

    match = pattern.search(old_source)
    if not match:
        return ""

    lines = old_source.splitlines()
    start = old_source[:match.start()].count("\n")

    if lang == Language.PYTHON:
        indent = len(match.group(1))
        end = _find_python_func_end(lines, start, indent)
    else:
        end = _find_brace_func_end(lines, start)

    return "\n".join(lines[start:end])


def _find_python_func_end(lines: list[str], start: int, indent: int) -> int:
    """Find the end of a Python function by indentation."""
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if not line.strip():
            continue
        current_indent = len(line) - len(line.lstrip())
        if current_indent <= indent:
            return i
    return len(lines)


def _find_brace_func_end(lines: list[str], start: int) -> int:
    """Find the end of a brace-delimited function."""
    depth = 0
    found_open = False
    for i in range(start, len(lines)):
        for ch in lines[i]:
            if ch == "{":
                depth += 1
                found_open = True
            elif ch == "}":
                depth -= 1
                if found_open and depth == 0:
                    return i + 1
    return len(lines)


def _extract_imports(source: str, lang: Language) -> str:
    """Extract import statements from source."""
    import re

    lines = source.splitlines()
    imports = []

    if lang == Language.PYTHON:
        for line in lines:
            stripped = line.strip()
            if stripped.startswith(("import ", "from ")):
                imports.append(stripped)
    else:
        for line in lines:
            stripped = line.strip()
            if stripped.startswith(("import ", "require(", "const ", "let ", "var ")):
                if "require(" in stripped or "from " in stripped:
                    imports.append(stripped)

    return "\n".join(imports)


def _get_context(lines: list[str], start: int, end: int, window: int = 5) -> str:
    """Get surrounding context lines."""
    ctx_start = max(0, start - 1 - window)
    ctx_end = min(len(lines), end + window)
    return "\n".join(lines[ctx_start : start - 1] + lines[end:ctx_end])
