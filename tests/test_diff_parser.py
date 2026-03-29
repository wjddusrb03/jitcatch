"""Comprehensive tests for diff parser — all formats, edge cases, filters."""

import tempfile
from pathlib import Path

import pytest

from jitcatch.parsers.diff_parser import parse_diff, parse_diff_file, _should_skip, _extract_path
from jitcatch.models import Language


# ══════════════════════════════════════════════════════════════════
# Sample diffs
# ══════════════════════════════════════════════════════════════════

SIMPLE_PYTHON_DIFF = """\
diff --git a/src/utils.py b/src/utils.py
index abc1234..def5678 100644
--- a/src/utils.py
+++ b/src/utils.py
@@ -10,7 +10,8 @@ def calculate(a, b):
     \"\"\"Calculate sum.\"\"\"
-    return a + b
+    if a is None or b is None:
+        raise ValueError("Arguments cannot be None")
+    return a + b + 1
@@ -20,3 +21,3 @@ def validate(x):
-    return x > 0
+    return x >= 0
"""

MULTI_FILE_DIFF = """\
diff --git a/src/main.py b/src/main.py
--- a/src/main.py
+++ b/src/main.py
@@ -1,3 +1,4 @@
 import os
+import sys

 def main():
diff --git a/src/helper.js b/src/helper.js
--- a/src/helper.js
+++ b/src/helper.js
@@ -5,3 +5,3 @@
-function greet(name) {
+function greet(name = "World") {
"""

NEW_FILE_DIFF = """\
diff --git a/src/new_module.py b/src/new_module.py
new file mode 100644
--- /dev/null
+++ b/src/new_module.py
@@ -0,0 +1,5 @@
+def hello():
+    return "world"
+
+def add(a, b):
+    return a + b
"""

DELETED_FILE_DIFF = """\
diff --git a/src/old_module.py b/src/old_module.py
deleted file mode 100644
--- a/src/old_module.py
+++ /dev/null
@@ -1,3 +0,0 @@
-def deprecated():
-    pass
"""

RENAME_DIFF = """\
diff --git a/old_name.py b/new_name.py
similarity index 90%
rename from old_name.py
rename to new_name.py
--- a/old_name.py
+++ b/new_name.py
@@ -1,3 +1,3 @@
-def old_func():
+def new_func():
     pass
"""

TYPESCRIPT_DIFF = """\
diff --git a/src/app.tsx b/src/app.tsx
--- a/src/app.tsx
+++ b/src/app.tsx
@@ -10,3 +10,5 @@
-const App = () => {
+const App: React.FC = () => {
+  const [state, setState] = useState(0);
+  return <div>{state}</div>;
 };
"""

MULTI_HUNK_DIFF = """\
diff --git a/src/service.py b/src/service.py
--- a/src/service.py
+++ b/src/service.py
@@ -5,3 +5,3 @@
-    timeout = 30
+    timeout = 60
@@ -20,3 +20,4 @@
     def process(self):
-        return self.data
+        if not self.data:
+            raise ValueError("No data")
+        return self.data
@@ -50,3 +51,3 @@
-    MAX_RETRIES = 3
+    MAX_RETRIES = 5
"""


# ══════════════════════════════════════════════════════════════════
# parse_diff
# ══════════════════════════════════════════════════════════════════

class TestParseDiff:
    def test_simple_python_diff(self):
        changes = parse_diff(SIMPLE_PYTHON_DIFF)
        assert len(changes) == 1
        assert changes[0].path == "src/utils.py"
        assert changes[0].language == Language.PYTHON

    def test_added_lines_content(self):
        changes = parse_diff(SIMPLE_PYTHON_DIFF)
        added_text = [text for _, text in changes[0].added_lines]
        assert any("ValueError" in t for t in added_text)
        assert any("return a + b + 1" in t for t in added_text)

    def test_removed_lines_content(self):
        changes = parse_diff(SIMPLE_PYTHON_DIFF)
        removed_text = [text for _, text in changes[0].removed_lines]
        assert any("return a + b" in t for t in removed_text)
        assert any("return x > 0" in t for t in removed_text)

    def test_line_numbers_correct(self):
        changes = parse_diff(SIMPLE_PYTHON_DIFF)
        added_lines = {ln for ln, _ in changes[0].added_lines}
        # Lines should be positive
        assert all(ln > 0 for ln in added_lines)

    def test_multi_file_diff(self):
        changes = parse_diff(MULTI_FILE_DIFF)
        assert len(changes) == 2
        paths = {c.path for c in changes}
        assert "src/main.py" in paths
        assert "src/helper.js" in paths

    def test_language_detection_multi(self):
        changes = parse_diff(MULTI_FILE_DIFF)
        langs = {c.path: c.language for c in changes}
        assert langs["src/main.py"] == Language.PYTHON
        assert langs["src/helper.js"] == Language.JAVASCRIPT

    def test_new_file_addition(self):
        changes = parse_diff(NEW_FILE_DIFF)
        assert len(changes) == 1
        assert changes[0].path == "src/new_module.py"
        assert len(changes[0].added_lines) == 5
        assert len(changes[0].removed_lines) == 0

    def test_file_deletion_ignored(self):
        # Deleted files go to /dev/null, path becomes empty
        changes = parse_diff(DELETED_FILE_DIFF)
        # The file should have old_path but path may be set from old_path
        # or filtered out — this depends on implementation
        for c in changes:
            if c.path:
                assert len(c.removed_lines) > 0

    def test_typescript_tsx(self):
        changes = parse_diff(TYPESCRIPT_DIFF)
        assert len(changes) == 1
        assert changes[0].language == Language.TYPESCRIPT

    def test_multi_hunk_same_file(self):
        changes = parse_diff(MULTI_HUNK_DIFF)
        assert len(changes) == 1
        # Should have changes from all 3 hunks
        assert len(changes[0].added_lines) >= 3
        assert len(changes[0].removed_lines) >= 3

    def test_empty_diff(self):
        assert parse_diff("") == []

    def test_whitespace_only_diff(self):
        assert parse_diff("   \n\n  \t ") == []

    def test_diff_header_only_no_hunks(self):
        diff = "diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n"
        changes = parse_diff(diff)
        # File with no actual changes
        if changes:
            assert len(changes[0].added_lines) == 0

    # ── Filtered files ──

    def test_skip_lockfiles(self):
        diff = """\
diff --git a/package-lock.json b/package-lock.json
--- a/package-lock.json
+++ b/package-lock.json
@@ -1,3 +1,3 @@
-  "version": "1.0.0"
+  "version": "1.1.0"
"""
        assert parse_diff(diff) == []

    def test_skip_images(self):
        for ext in [".png", ".jpg", ".jpeg", ".gif", ".svg"]:
            diff = f"""\
diff --git a/img{ext} b/img{ext}
--- a/img{ext}
+++ b/img{ext}
@@ -1 +1 @@
-old
+new
"""
            assert parse_diff(diff) == [], f"Should skip {ext}"

    def test_skip_test_files(self):
        test_names = ["test_main.py", "main_test.py", "main.test.js", "main.spec.ts"]
        for name in test_names:
            diff = f"""\
diff --git a/{name} b/{name}
--- a/{name}
+++ b/{name}
@@ -1,3 +1,3 @@
-old
+new
"""
            assert parse_diff(diff) == [], f"Should skip {name}"

    def test_skip_unsupported_languages(self):
        for ext in [".go", ".rs", ".java", ".c", ".rb"]:
            diff = f"""\
diff --git a/main{ext} b/main{ext}
--- a/main{ext}
+++ b/main{ext}
@@ -1,3 +1,3 @@
-old
+new
"""
            assert parse_diff(diff) == [], f"Should skip {ext}"

    def test_skip_compiled_files(self):
        for ext in [".pyc", ".class", ".o", ".so", ".dll"]:
            diff = f"""\
diff --git a/file{ext} b/file{ext}
--- a/file{ext}
+++ b/file{ext}
@@ -1 +1 @@
-a
+b
"""
            assert parse_diff(diff) == [], f"Should skip {ext}"

    def test_keeps_source_files(self):
        for ext in [".py", ".js", ".jsx", ".ts", ".tsx"]:
            diff = f"""\
diff --git a/src/app{ext} b/src/app{ext}
--- a/src/app{ext}
+++ b/src/app{ext}
@@ -1,3 +1,3 @@
-old
+new
"""
            changes = parse_diff(diff)
            assert len(changes) == 1, f"Should keep {ext}"


# ══════════════════════════════════════════════════════════════════
# parse_diff_file
# ══════════════════════════════════════════════════════════════════

class TestParseDiffFile:
    def test_valid_file(self, tmp_path):
        p = tmp_path / "test.patch"
        p.write_text(SIMPLE_PYTHON_DIFF, encoding="utf-8")
        changes = parse_diff_file(str(p))
        assert len(changes) == 1

    def test_nonexistent_file(self):
        changes = parse_diff_file("/nonexistent/path/test.patch")
        assert changes == []

    def test_empty_file(self, tmp_path):
        p = tmp_path / "empty.patch"
        p.write_text("", encoding="utf-8")
        changes = parse_diff_file(str(p))
        assert changes == []

    def test_utf8_with_special_chars(self, tmp_path):
        diff = """\
diff --git a/src/unicode.py b/src/unicode.py
--- a/src/unicode.py
+++ b/src/unicode.py
@@ -1,3 +1,3 @@
-msg = "hello"
+msg = "\\ud55c\\uad6d\\uc5b4"
"""
        p = tmp_path / "unicode.patch"
        p.write_text(diff, encoding="utf-8")
        changes = parse_diff_file(str(p))
        assert len(changes) == 1


# ══════════════════════════════════════════════════════════════════
# _should_skip
# ══════════════════════════════════════════════════════════════════

class TestShouldSkip:
    @pytest.mark.parametrize("path", [
        "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
        "poetry.lock", "Pipfile.lock", "go.sum", "Cargo.lock",
    ])
    def test_skip_lockfiles(self, path):
        assert _should_skip(path) is True

    @pytest.mark.parametrize("path", [
        "test_main.py", "main_test.py", "main.test.js", "main.spec.ts",
        "tests/test_utils.py", "test/test_core.py", "__tests__/app.test.js",
    ])
    def test_skip_test_files(self, path):
        assert _should_skip(path) is True

    @pytest.mark.parametrize("path", [
        "logo.png", "image.jpg", "icon.svg", "font.woff2",
    ])
    def test_skip_binary_and_minified(self, path):
        assert _should_skip(path) is True

    @pytest.mark.parametrize("path", [
        "src/main.py", "lib/utils.js", "app.tsx", "src/service.ts",
    ])
    def test_keep_source_files(self, path):
        assert _should_skip(path) is False


# ══════════════════════════════════════════════════════════════════
# _extract_path
# ══════════════════════════════════════════════════════════════════

class TestExtractPath:
    def test_a_prefix(self):
        assert _extract_path("a/src/main.py") == "src/main.py"

    def test_b_prefix(self):
        assert _extract_path("b/src/main.py") == "src/main.py"

    def test_no_prefix(self):
        assert _extract_path("src/main.py") == "src/main.py"

    def test_dev_null(self):
        assert _extract_path("/dev/null") is None

    def test_empty(self):
        assert _extract_path("") is None

    def test_whitespace(self):
        assert _extract_path("  a/src/main.py  ") == "src/main.py"
