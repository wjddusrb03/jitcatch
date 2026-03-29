"""Parse unified diff format into structured FileChange objects."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from ..models import FileChange, Language

logger = logging.getLogger(__name__)

# File extensions to skip (noise files)
SKIP_EXTENSIONS = {
    ".lock", ".sum", ".mod", ".png", ".jpg", ".jpeg", ".gif", ".svg",
    ".ico", ".woff", ".woff2", ".ttf", ".eot", ".map", ".min.js",
    ".min.css", ".pyc", ".pyo", ".class", ".o", ".so", ".dll",
}

SKIP_PATTERNS = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
    "Pipfile.lock", "go.sum", ".gitignore", ".gitattributes",
    "requirements.txt", "Cargo.lock",
}

SUPPORTED_EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx"}


def parse_diff_file(diff_file: str) -> list[FileChange]:
    """Parse a diff from a file path."""
    path = Path(diff_file)
    if not path.exists():
        logger.error(f"Diff file not found: {diff_file}")
        return []
    return parse_diff(path.read_text(encoding="utf-8", errors="replace"))


def parse_diff(diff_text: str) -> list[FileChange]:
    """Parse unified diff text into FileChange objects.

    Handles both `git diff` and `git diff --no-prefix` formats.
    Filters out noise files (lockfiles, images, etc.).
    """
    if not diff_text.strip():
        return []

    changes: list[FileChange] = []
    current_file: FileChange | None = None
    in_hunk = False
    old_line = 0
    new_line = 0

    for line in diff_text.splitlines():
        # New file header
        if line.startswith("diff --git"):
            if current_file:
                changes.append(current_file)
            current_file = None
            in_hunk = False
            continue

        # File paths
        if line.startswith("--- "):
            old_path = _extract_path(line[4:])
            if current_file is None:
                current_file = FileChange(path="")
            if old_path and old_path != "/dev/null":
                current_file.old_path = old_path
            continue

        if line.startswith("+++ "):
            new_path = _extract_path(line[4:])
            if current_file is None:
                current_file = FileChange(path="")
            if new_path and new_path != "/dev/null":
                current_file.path = new_path
            elif current_file.old_path:
                current_file.path = current_file.old_path
            continue

        # Hunk header
        hunk_match = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
        if hunk_match:
            old_line = int(hunk_match.group(1))
            new_line = int(hunk_match.group(2))
            in_hunk = True
            continue

        if not in_hunk or current_file is None:
            continue

        # Diff content
        if line.startswith("+") and not line.startswith("+++"):
            current_file.added_lines.append((new_line, line[1:]))
            new_line += 1
        elif line.startswith("-") and not line.startswith("---"):
            current_file.removed_lines.append((old_line, line[1:]))
            old_line += 1
        else:
            old_line += 1
            new_line += 1

    if current_file:
        changes.append(current_file)

    # Filter and enrich
    filtered = []
    for change in changes:
        if not change.path:
            continue
        if _should_skip(change.path):
            logger.debug(f"Skipping noise file: {change.path}")
            continue
        ext = Path(change.path).suffix
        if ext not in SUPPORTED_EXTENSIONS:
            logger.debug(f"Skipping unsupported extension: {change.path}")
            continue
        try:
            change.language = Language.from_extension(ext)
        except ValueError:
            continue
        filtered.append(change)

    logger.info(f"Parsed {len(filtered)} relevant file changes from diff")
    return filtered


def _extract_path(raw: str) -> str | None:
    """Extract file path from diff header line."""
    raw = raw.strip()
    if not raw or raw == "/dev/null":
        return None
    # Remove a/ or b/ prefix
    if re.match(r"^[ab]/", raw):
        raw = raw[2:]
    return raw


def _should_skip(path: str) -> bool:
    """Check if a file should be skipped."""
    name = Path(path).name
    ext = Path(path).suffix

    if name in SKIP_PATTERNS:
        return True
    if ext in SKIP_EXTENSIONS:
        return True
    # Skip test files (we don't generate catching tests for test changes)
    if "test_" in name or "_test." in name or ".test." in name or ".spec." in name:
        return True
    if "/test/" in path or "/tests/" in path or "/__tests__/" in path:
        return True

    return False
