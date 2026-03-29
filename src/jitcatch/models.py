"""Core data models for JiTCatch."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class Language(str, Enum):
    """Supported programming languages."""

    PYTHON = "python"
    JAVASCRIPT = "javascript"
    TYPESCRIPT = "typescript"

    @classmethod
    def from_extension(cls, ext: str) -> Language:
        mapping = {
            ".py": cls.PYTHON,
            ".js": cls.JAVASCRIPT,
            ".jsx": cls.JAVASCRIPT,
            ".ts": cls.TYPESCRIPT,
            ".tsx": cls.TYPESCRIPT,
        }
        result = mapping.get(ext.lower())
        if result is None:
            raise ValueError(f"Unsupported file extension: {ext}")
        return result


class TestFramework(str, Enum):
    """Supported test frameworks."""

    PYTEST = "pytest"
    JEST = "jest"
    VITEST = "vitest"

    @classmethod
    def default_for(cls, lang: Language) -> TestFramework:
        if lang == Language.PYTHON:
            return cls.PYTEST
        return cls.JEST


class Severity(str, Enum):
    """Bug severity levels."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class MutantType(str, Enum):
    """Types of mutations applied to code."""

    OPERATOR_SWAP = "operator_swap"
    NULL_CHECK_REMOVAL = "null_check_removal"
    BOUNDARY_CHANGE = "boundary_change"
    RETURN_VALUE_CHANGE = "return_value_change"
    CONDITION_FLIP = "condition_flip"
    EXCEPTION_REMOVAL = "exception_removal"
    ARGUMENT_SWAP = "argument_swap"
    OFF_BY_ONE = "off_by_one"
    TYPE_CHANGE = "type_change"
    DEFAULT_VALUE_CHANGE = "default_value_change"


@dataclass
class FileChange:
    """A changed file in a PR diff."""

    path: str
    old_path: str | None = None
    added_lines: list[tuple[int, str]] = field(default_factory=list)
    removed_lines: list[tuple[int, str]] = field(default_factory=list)
    language: Language | None = None

    @property
    def is_rename(self) -> bool:
        return self.old_path is not None and self.old_path != self.path

    @property
    def extension(self) -> str:
        return Path(self.path).suffix


@dataclass
class FunctionChange:
    """A changed function extracted from a diff."""

    name: str
    file_path: str
    language: Language
    start_line: int
    end_line: int
    old_source: str
    new_source: str
    context: str = ""
    imports: str = ""

    @property
    def changed_lines(self) -> int:
        old_lines = set(self.old_source.splitlines())
        new_lines = set(self.new_source.splitlines())
        return len(old_lines.symmetric_difference(new_lines))


@dataclass
class Mutant:
    """A mutated version of changed code."""

    id: str
    function: FunctionChange
    mutant_type: MutantType
    description: str
    mutated_code: str
    original_code: str
    target_line: int | None = None

    @property
    def label(self) -> str:
        return f"{self.function.name}::{self.mutant_type.value}::{self.id[:8]}"


@dataclass
class CatchingTest:
    """A test designed to catch a specific mutation/regression."""

    id: str
    name: str
    code: str
    target_function: str
    target_file: str
    mutant: Mutant | None = None
    description: str = ""
    severity: Severity = Severity.MEDIUM
    framework: TestFramework = TestFramework.PYTEST

    # Execution results
    parent_passed: bool | None = None
    current_failed: bool | None = None
    parent_output: str = ""
    current_output: str = ""

    # Assessment
    confidence: float = 0.0
    is_true_positive: bool | None = None
    assessment_reason: str = ""

    @property
    def is_catching(self) -> bool:
        """A catching test passes on parent but fails on current change."""
        return self.parent_passed is True and self.current_failed is True


@dataclass
class AssessmentResult:
    """Result from the 3-layer assessor pipeline."""

    test_id: str
    rule_based_pass: bool = True
    rule_based_reasons: list[str] = field(default_factory=list)
    probability_score: float = 0.0
    semantic_pass: bool = True
    semantic_reason: str = ""

    @property
    def final_confidence(self) -> float:
        if not self.rule_based_pass:
            return 0.0
        base = self.probability_score
        if not self.semantic_pass:
            base *= 0.3
        return min(1.0, max(0.0, base))

    @property
    def is_true_positive(self) -> bool:
        return self.rule_based_pass and self.final_confidence >= 0.5


@dataclass
class CatchReport:
    """Final report of all catching test results."""

    bugs_found: int = 0
    tests_generated: int = 0
    tests_executed: int = 0
    true_positives: int = 0
    false_positives: int = 0
    catches: list[CatchingTest] = field(default_factory=list)
    duration_seconds: float = 0.0
    llm_calls: int = 0
    llm_tokens_used: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "bugs_found": self.bugs_found,
            "tests_generated": self.tests_generated,
            "tests_executed": self.tests_executed,
            "true_positives": self.true_positives,
            "false_positives": self.false_positives,
            "catches": [
                {
                    "id": c.id,
                    "name": c.name,
                    "target_function": c.target_function,
                    "target_file": c.target_file,
                    "severity": c.severity.value,
                    "confidence": c.confidence,
                    "description": c.description,
                    "test_code": c.code,
                }
                for c in self.catches
            ],
            "duration_seconds": round(self.duration_seconds, 2),
            "llm_calls": self.llm_calls,
            "llm_tokens_used": self.llm_tokens_used,
        }


@dataclass
class Config:
    """Runtime configuration."""

    llm_provider: str = "claude"
    api_key: str = ""
    model: str = ""
    language: str = "auto"
    test_framework: str = "auto"
    max_mutants: int = 3
    max_tests: int = 10
    confidence_threshold: float = 0.7
    timeout_seconds: int = 300
    repo_path: str = "."
    diff_file: str = ""

    # GitHub integration
    comment_on_pr: bool = False
    pr_number: int = 0
    repo_name: str = ""
    github_token: str = ""
    output_json: str = ""

    def get_model(self) -> str:
        if self.model:
            return self.model
        if self.llm_provider == "claude":
            return "claude-sonnet-4-20250514"
        return "gpt-4o"

    def get_language(self) -> Language | None:
        if self.language == "auto":
            return None
        return Language(self.language)

    def get_framework(self) -> TestFramework | None:
        if self.test_framework == "auto":
            return None
        return TestFramework(self.test_framework)
