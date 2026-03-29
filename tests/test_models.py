"""Comprehensive tests for data models — covers all branches and edge cases."""

import pytest

from jitcatch.models import (
    AssessmentResult,
    CatchingTest,
    CatchReport,
    Config,
    FileChange,
    FunctionChange,
    Language,
    Mutant,
    MutantType,
    Severity,
    TestFramework,
)


# ══════════════════════════════════════════════════════════════════
# Language
# ══════���═══════════════════════════════════════════════════════════

class TestLanguage:
    @pytest.mark.parametrize("ext,expected", [
        (".py", Language.PYTHON),
        (".js", Language.JAVASCRIPT),
        (".jsx", Language.JAVASCRIPT),
        (".ts", Language.TYPESCRIPT),
        (".tsx", Language.TYPESCRIPT),
    ])
    def test_from_supported_extensions(self, ext, expected):
        assert Language.from_extension(ext) == expected

    @pytest.mark.parametrize("ext", [".go", ".rs", ".java", ".c", ".rb", ".php", ""])
    def test_unsupported_extension_raises(self, ext):
        with pytest.raises(ValueError, match="Unsupported"):
            Language.from_extension(ext)

    def test_case_insensitive(self):
        assert Language.from_extension(".PY") == Language.PYTHON
        assert Language.from_extension(".Js") == Language.JAVASCRIPT
        assert Language.from_extension(".TSX") == Language.TYPESCRIPT

    def test_enum_values(self):
        assert Language.PYTHON.value == "python"
        assert Language.JAVASCRIPT.value == "javascript"
        assert Language.TYPESCRIPT.value == "typescript"


class TestTestFramework:
    def test_default_for_python(self):
        assert TestFramework.default_for(Language.PYTHON) == TestFramework.PYTEST

    def test_default_for_javascript(self):
        assert TestFramework.default_for(Language.JAVASCRIPT) == TestFramework.JEST

    def test_default_for_typescript(self):
        assert TestFramework.default_for(Language.TYPESCRIPT) == TestFramework.JEST

    def test_enum_values(self):
        assert TestFramework.PYTEST.value == "pytest"
        assert TestFramework.JEST.value == "jest"
        assert TestFramework.VITEST.value == "vitest"


class TestSeverity:
    def test_all_values(self):
        assert Severity.CRITICAL.value == "critical"
        assert Severity.HIGH.value == "high"
        assert Severity.MEDIUM.value == "medium"
        assert Severity.LOW.value == "low"


class TestMutantType:
    def test_all_10_types(self):
        types = [
            MutantType.OPERATOR_SWAP, MutantType.NULL_CHECK_REMOVAL,
            MutantType.BOUNDARY_CHANGE, MutantType.RETURN_VALUE_CHANGE,
            MutantType.CONDITION_FLIP, MutantType.EXCEPTION_REMOVAL,
            MutantType.ARGUMENT_SWAP, MutantType.OFF_BY_ONE,
            MutantType.TYPE_CHANGE, MutantType.DEFAULT_VALUE_CHANGE,
        ]
        assert len(types) == 10
        assert len(set(t.value for t in types)) == 10


# ══════════════════════════════════════════════════════════════════
# FileChange
# ══════════════════════════════════════════════════════════════════

class TestFileChange:
    def test_basic_creation(self):
        fc = FileChange(path="src/main.py")
        assert fc.path == "src/main.py"
        assert fc.old_path is None
        assert fc.added_lines == []
        assert fc.removed_lines == []
        assert fc.language is None

    def test_is_rename_true(self):
        fc = FileChange(path="new.py", old_path="old.py")
        assert fc.is_rename is True

    def test_is_rename_false_no_old(self):
        assert FileChange(path="main.py").is_rename is False

    def test_is_rename_false_same_path(self):
        assert FileChange(path="main.py", old_path="main.py").is_rename is False

    def test_extension(self):
        assert FileChange(path="src/utils/helper.py").extension == ".py"
        assert FileChange(path="app.tsx").extension == ".tsx"
        assert FileChange(path="no_ext").extension == ""

    def test_with_changes(self):
        fc = FileChange(
            path="a.py",
            added_lines=[(10, "new line"), (11, "another")],
            removed_lines=[(10, "old line")],
        )
        assert len(fc.added_lines) == 2
        assert len(fc.removed_lines) == 1


# ══════════════════════════════════════════════════════════════════
# FunctionChange
# ══════════════════════════════════════════════════════════════════

class TestFunctionChange:
    def test_changed_lines_with_differences(self):
        fc = FunctionChange(
            name="foo", file_path="t.py", language=Language.PYTHON,
            start_line=1, end_line=5,
            old_source="def foo():\n    return 1",
            new_source="def foo():\n    return 2",
        )
        assert fc.changed_lines > 0

    def test_no_changes(self):
        src = "def foo():\n    return 1"
        fc = FunctionChange(
            name="foo", file_path="t.py", language=Language.PYTHON,
            start_line=1, end_line=2, old_source=src, new_source=src,
        )
        assert fc.changed_lines == 0

    def test_empty_old_source(self):
        fc = FunctionChange(
            name="new_func", file_path="t.py", language=Language.PYTHON,
            start_line=1, end_line=3, old_source="",
            new_source="def new_func():\n    pass",
        )
        assert fc.changed_lines > 0

    def test_multiline_changes(self):
        fc = FunctionChange(
            name="big", file_path="t.py", language=Language.PYTHON,
            start_line=1, end_line=10,
            old_source="\n".join(f"line {i}" for i in range(10)),
            new_source="\n".join(f"changed {i}" for i in range(10)),
        )
        assert fc.changed_lines == 20  # All different

    def test_context_and_imports(self):
        fc = FunctionChange(
            name="f", file_path="t.py", language=Language.PYTHON,
            start_line=1, end_line=1, old_source="", new_source="pass",
            context="# context", imports="import os",
        )
        assert fc.context == "# context"
        assert fc.imports == "import os"


# ══════════════════════════════════════════════════════════════════
# Mutant
# ══════════════════════════════════════════════════════════════════

class TestMutant:
    @pytest.fixture
    def func(self):
        return FunctionChange(
            name="calc", file_path="m.py", language=Language.PYTHON,
            start_line=1, end_line=3, old_source="", new_source="pass",
        )

    def test_label_format(self, func):
        m = Mutant(
            id="abcdef123456", function=func,
            mutant_type=MutantType.OFF_BY_ONE,
            description="test", mutated_code="x", original_code="y",
        )
        assert m.label == "calc::off_by_one::abcdef12"

    def test_label_with_short_id(self, func):
        m = Mutant(
            id="abc", function=func,
            mutant_type=MutantType.OPERATOR_SWAP,
            description="t", mutated_code="x", original_code="y",
        )
        # id[:8] on short string
        assert "abc" in m.label

    def test_target_line_optional(self, func):
        m = Mutant(
            id="x", function=func, mutant_type=MutantType.CONDITION_FLIP,
            description="", mutated_code="", original_code="",
        )
        assert m.target_line is None

    def test_target_line_set(self, func):
        m = Mutant(
            id="x", function=func, mutant_type=MutantType.CONDITION_FLIP,
            description="", mutated_code="", original_code="",
            target_line=42,
        )
        assert m.target_line == 42


# ══════════════════════════════════════════════════════════════════
# CatchingTest
# ══════════════════════════════════════════════════════════════════

class TestCatchingTest:
    def test_is_catching_true(self):
        ct = CatchingTest(
            id="t1", name="test_a", code="assert 1", target_function="a",
            target_file="a.py", parent_passed=True, current_failed=True,
        )
        assert ct.is_catching is True

    def test_not_catching_both_pass(self):
        ct = CatchingTest(
            id="t2", name="test_b", code="", target_function="b",
            target_file="b.py", parent_passed=True, current_failed=False,
        )
        assert ct.is_catching is False

    def test_not_catching_both_fail(self):
        ct = CatchingTest(
            id="t3", name="test_c", code="", target_function="c",
            target_file="c.py", parent_passed=False, current_failed=True,
        )
        assert ct.is_catching is False

    def test_not_catching_none_parent(self):
        ct = CatchingTest(
            id="t4", name="test_d", code="", target_function="d",
            target_file="d.py", parent_passed=None, current_failed=True,
        )
        assert ct.is_catching is False

    def test_not_catching_none_current(self):
        ct = CatchingTest(
            id="t5", name="test_e", code="", target_function="e",
            target_file="e.py", parent_passed=True, current_failed=None,
        )
        assert ct.is_catching is False

    def test_not_catching_initial_state(self):
        ct = CatchingTest(
            id="t6", name="test_f", code="", target_function="f",
            target_file="f.py",
        )
        assert ct.is_catching is False
        assert ct.parent_passed is None
        assert ct.current_failed is None
        assert ct.confidence == 0.0
        assert ct.is_true_positive is None

    def test_default_severity(self):
        ct = CatchingTest(id="x", name="t", code="", target_function="", target_file="")
        assert ct.severity == Severity.MEDIUM

    def test_default_framework(self):
        ct = CatchingTest(id="x", name="t", code="", target_function="", target_file="")
        assert ct.framework == TestFramework.PYTEST


# ══════════════════════════════════════════════════════════════════
# AssessmentResult
# ══════════════════════════════════════════════════════════════════

class TestAssessmentResult:
    def test_high_confidence_true_positive(self):
        ar = AssessmentResult(
            test_id="t1", rule_based_pass=True,
            probability_score=0.9, semantic_pass=True,
        )
        assert ar.final_confidence == 0.9
        assert ar.is_true_positive is True

    def test_rule_based_rejection_zeroes_confidence(self):
        ar = AssessmentResult(
            test_id="t2", rule_based_pass=False,
            probability_score=0.95, semantic_pass=True,
        )
        assert ar.final_confidence == 0.0
        assert ar.is_true_positive is False

    def test_semantic_misalignment_reduces_score(self):
        ar = AssessmentResult(
            test_id="t3", rule_based_pass=True,
            probability_score=0.8, semantic_pass=False,
        )
        assert ar.final_confidence == pytest.approx(0.24, abs=0.01)
        assert ar.is_true_positive is False

    def test_low_probability(self):
        ar = AssessmentResult(
            test_id="t4", rule_based_pass=True,
            probability_score=0.3, semantic_pass=True,
        )
        assert ar.final_confidence == 0.3
        assert ar.is_true_positive is False  # < 0.5

    def test_exactly_threshold(self):
        ar = AssessmentResult(
            test_id="t5", rule_based_pass=True,
            probability_score=0.5, semantic_pass=True,
        )
        assert ar.is_true_positive is True  # >= 0.5

    def test_confidence_clamped_max(self):
        ar = AssessmentResult(
            test_id="t6", rule_based_pass=True,
            probability_score=1.5, semantic_pass=True,
        )
        assert ar.final_confidence == 1.0

    def test_confidence_clamped_min(self):
        ar = AssessmentResult(
            test_id="t7", rule_based_pass=True,
            probability_score=-0.5, semantic_pass=True,
        )
        assert ar.final_confidence == 0.0

    def test_zero_probability(self):
        ar = AssessmentResult(
            test_id="t8", rule_based_pass=True,
            probability_score=0.0, semantic_pass=True,
        )
        assert ar.final_confidence == 0.0
        assert ar.is_true_positive is False

    def test_default_values(self):
        ar = AssessmentResult(test_id="t9")
        assert ar.rule_based_pass is True
        assert ar.rule_based_reasons == []
        assert ar.probability_score == 0.0
        assert ar.semantic_pass is True
        assert ar.semantic_reason == ""


# ══════════════════════════════════════════════════════════════════
# CatchReport
# ══════════════════════════════════════════════════════════════════

class TestCatchReport:
    def test_empty_report_to_dict(self):
        r = CatchReport()
        d = r.to_dict()
        assert d["bugs_found"] == 0
        assert d["tests_generated"] == 0
        assert d["catches"] == []
        assert d["duration_seconds"] == 0.0
        assert d["llm_calls"] == 0

    def test_report_with_catches_serialization(self):
        ct = CatchingTest(
            id="t1", name="test_catch", code="assert 1 == 2",
            target_function="foo", target_file="foo.py",
            severity=Severity.HIGH, confidence=0.85,
            description="Catches off-by-one",
        )
        r = CatchReport(bugs_found=1, catches=[ct], duration_seconds=5.123)
        d = r.to_dict()
        assert d["bugs_found"] == 1
        assert len(d["catches"]) == 1
        assert d["catches"][0]["severity"] == "high"
        assert d["catches"][0]["confidence"] == 0.85
        assert d["catches"][0]["test_code"] == "assert 1 == 2"
        assert d["duration_seconds"] == 5.12  # rounded

    def test_report_multiple_catches(self):
        catches = [
            CatchingTest(
                id=f"t{i}", name=f"test_{i}", code="", target_function=f"fn{i}",
                target_file="f.py", severity=s, confidence=0.9,
            )
            for i, s in enumerate([Severity.CRITICAL, Severity.HIGH, Severity.LOW])
        ]
        r = CatchReport(bugs_found=3, catches=catches)
        d = r.to_dict()
        assert len(d["catches"]) == 3
        severities = [c["severity"] for c in d["catches"]]
        assert "critical" in severities
        assert "high" in severities
        assert "low" in severities

    def test_report_stats(self):
        r = CatchReport(
            tests_generated=20, tests_executed=18,
            true_positives=3, false_positives=5,
            llm_calls=15, llm_tokens_used=25000,
        )
        d = r.to_dict()
        assert d["tests_generated"] == 20
        assert d["tests_executed"] == 18
        assert d["llm_calls"] == 15
        assert d["llm_tokens_used"] == 25000


# ══════════════════════════════════════════════════════════════════
# Config
# ══════════════════════════════════════════════════════════════════

class TestConfig:
    def test_default_model_claude(self):
        c = Config(llm_provider="claude")
        assert "claude" in c.get_model()

    def test_default_model_openai(self):
        c = Config(llm_provider="openai")
        assert c.get_model() == "gpt-4o"

    def test_custom_model_overrides(self):
        c = Config(llm_provider="claude", model="my-custom-model")
        assert c.get_model() == "my-custom-model"

    def test_auto_language_returns_none(self):
        assert Config(language="auto").get_language() is None

    def test_specific_language(self):
        assert Config(language="python").get_language() == Language.PYTHON
        assert Config(language="javascript").get_language() == Language.JAVASCRIPT
        assert Config(language="typescript").get_language() == Language.TYPESCRIPT

    def test_auto_framework_returns_none(self):
        assert Config(test_framework="auto").get_framework() is None

    def test_specific_framework(self):
        assert Config(test_framework="pytest").get_framework() == TestFramework.PYTEST
        assert Config(test_framework="jest").get_framework() == TestFramework.JEST
        assert Config(test_framework="vitest").get_framework() == TestFramework.VITEST

    def test_default_values(self):
        c = Config()
        assert c.llm_provider == "claude"
        assert c.api_key == ""
        assert c.max_mutants == 3
        assert c.max_tests == 10
        assert c.confidence_threshold == 0.7
        assert c.timeout_seconds == 300
        assert c.comment_on_pr is False
        assert c.pr_number == 0

    def test_all_fields_settable(self):
        c = Config(
            llm_provider="openai", api_key="sk-test", model="gpt-4",
            language="python", test_framework="pytest",
            max_mutants=5, max_tests=20, confidence_threshold=0.8,
            timeout_seconds=600, repo_path="/repo", diff_file="d.patch",
            comment_on_pr=True, pr_number=42, repo_name="owner/repo",
            github_token="ghp_xxx", output_json="out.json",
        )
        assert c.llm_provider == "openai"
        assert c.api_key == "sk-test"
        assert c.pr_number == 42
        assert c.confidence_threshold == 0.8
