"""Comprehensive tests for mutant and test generators — LLM mocking, edge cases."""

import json
from unittest.mock import MagicMock, patch

import pytest

from jitcatch.generators.mutant_gen import generate_mutants, _lang_extension
from jitcatch.generators.test_gen import generate_catching_tests, _format_mutants
from jitcatch.llm_client import LLMClient, LLMResponse
from jitcatch.models import (
    Config,
    FunctionChange,
    Language,
    Mutant,
    MutantType,
    Severity,
    TestFramework,
)


# ══════════════════════════════════════════════════════════════════
# Fixtures
# ══════════════════════════════════════════════════════════════════

@pytest.fixture
def sample_function():
    return FunctionChange(
        name="calculate",
        file_path="src/math.py",
        language=Language.PYTHON,
        start_line=10,
        end_line=15,
        old_source="def calculate(a, b):\n    return a + b",
        new_source="def calculate(a, b):\n    return a + b + 1",
        imports="import math",
    )


@pytest.fixture
def new_function():
    """A brand new function with no old source."""
    return FunctionChange(
        name="new_func",
        file_path="src/new.py",
        language=Language.PYTHON,
        start_line=1,
        end_line=3,
        old_source="",
        new_source="def new_func(x):\n    return x * 2",
    )


@pytest.fixture
def js_function():
    return FunctionChange(
        name="greet",
        file_path="src/utils.js",
        language=Language.JAVASCRIPT,
        start_line=5,
        end_line=8,
        old_source="function greet(name) {\n  return `Hello ${name}`;\n}",
        new_source='function greet(name = "World") {\n  return `Hello ${name}`;\n}',
    )


def _mock_llm(response_data):
    """Create a mock LLM client that returns given data as JSON."""
    llm = MagicMock(spec=LLMClient)
    llm.call_json.return_value = response_data
    llm.stats = {"calls": 0, "tokens": 0}
    return llm


# ══════════════════════════════════════════════════════════════════
# generate_mutants
# ══════════════════════════════════════════════════════════════════

class TestGenerateMutants:
    def test_basic_mutant_generation(self, sample_function):
        llm = _mock_llm([
            {
                "mutant_type": "operator_swap",
                "description": "Changed + to -",
                "mutated_code": "def calculate(a, b):\n    return a - b + 1",
                "target_line": 12,
            },
            {
                "mutant_type": "off_by_one",
                "description": "Removed +1",
                "mutated_code": "def calculate(a, b):\n    return a + b",
                "target_line": 12,
            },
        ])

        mutants = generate_mutants([sample_function], llm, max_mutants_per_function=3)
        assert len(mutants) == 2
        assert mutants[0].mutant_type == MutantType.OPERATOR_SWAP
        assert mutants[1].mutant_type == MutantType.OFF_BY_ONE
        assert mutants[0].function.name == "calculate"

    def test_empty_functions_list(self):
        llm = _mock_llm([])
        mutants = generate_mutants([], llm)
        assert mutants == []
        llm.call_json.assert_not_called()

    def test_function_with_empty_source(self):
        func = FunctionChange(
            name="empty", file_path="e.py", language=Language.PYTHON,
            start_line=1, end_line=1, old_source="", new_source="",
        )
        llm = _mock_llm([])
        mutants = generate_mutants([func], llm)
        assert mutants == []
        llm.call_json.assert_not_called()

    def test_llm_returns_dict_with_mutants_key(self, sample_function):
        llm = _mock_llm({
            "mutants": [{
                "mutant_type": "condition_flip",
                "description": "Negated condition",
                "mutated_code": "def calculate(a, b):\n    return -(a + b + 1)",
            }]
        })
        mutants = generate_mutants([sample_function], llm)
        assert len(mutants) == 1

    def test_invalid_mutant_type_falls_back(self, sample_function):
        llm = _mock_llm([{
            "mutant_type": "totally_invalid_type",
            "description": "test",
            "mutated_code": "code",
        }])
        mutants = generate_mutants([sample_function], llm)
        assert len(mutants) == 1
        assert mutants[0].mutant_type == MutantType.OPERATOR_SWAP  # fallback

    def test_empty_mutated_code_skipped(self, sample_function):
        llm = _mock_llm([{
            "mutant_type": "operator_swap",
            "description": "test",
            "mutated_code": "",
        }])
        mutants = generate_mutants([sample_function], llm)
        assert mutants == []

    def test_whitespace_only_mutated_code_skipped(self, sample_function):
        llm = _mock_llm([{
            "mutant_type": "operator_swap",
            "description": "test",
            "mutated_code": "   \n  ",
        }])
        mutants = generate_mutants([sample_function], llm)
        assert mutants == []

    def test_max_mutants_truncation(self, sample_function):
        llm = _mock_llm([
            {"mutant_type": "operator_swap", "description": f"m{i}", "mutated_code": f"code{i}"}
            for i in range(10)
        ])
        mutants = generate_mutants([sample_function], llm, max_mutants_per_function=2)
        assert len(mutants) == 2

    def test_llm_exception_handled(self, sample_function):
        llm = MagicMock(spec=LLMClient)
        llm.call_json.side_effect = Exception("API Error")
        llm.stats = {"calls": 0, "tokens": 0}
        mutants = generate_mutants([sample_function], llm)
        assert mutants == []

    def test_malformed_mutant_data_skipped(self, sample_function):
        llm = _mock_llm([
            {"mutant_type": "operator_swap"},  # missing mutated_code
            None,  # None entry
            "just a string",  # wrong type
        ])
        mutants = generate_mutants([sample_function], llm)
        # All should be skipped gracefully
        assert len(mutants) == 0

    def test_multiple_functions(self, sample_function, new_function):
        llm = _mock_llm([{
            "mutant_type": "return_value_change",
            "description": "Changed return",
            "mutated_code": "changed",
        }])
        mutants = generate_mutants([sample_function, new_function], llm)
        assert len(mutants) == 2  # One per function
        assert llm.call_json.call_count == 2

    def test_mutant_id_is_deterministic(self, sample_function):
        llm = _mock_llm([{
            "mutant_type": "operator_swap",
            "description": "test",
            "mutated_code": "code",
        }])
        m1 = generate_mutants([sample_function], llm)
        m2 = generate_mutants([sample_function], llm)
        assert m1[0].id == m2[0].id

    def test_new_function_no_old_source(self, new_function):
        llm = _mock_llm([{
            "mutant_type": "return_value_change",
            "description": "Changed return",
            "mutated_code": "def new_func(x):\n    return x * 3",
        }])
        mutants = generate_mutants([new_function], llm)
        assert len(mutants) == 1


class TestLangExtension:
    def test_python(self):
        assert _lang_extension("python") == "python"

    def test_javascript(self):
        assert _lang_extension("javascript") == "javascript"

    def test_typescript(self):
        assert _lang_extension("typescript") == "typescript"

    def test_unknown_passthrough(self):
        assert _lang_extension("rust") == "rust"


# ══════════════════════════════════════════════════════════════════
# generate_catching_tests
# ══════════════════════════════════════════════════════════════════

class TestGenerateCatchingTests:
    def test_basic_test_generation(self, sample_function):
        func = sample_function
        mutant = Mutant(
            id="m1", function=func, mutant_type=MutantType.OFF_BY_ONE,
            description="Off by one", mutated_code="return a + b",
            original_code="return a + b + 1",
        )

        llm = _mock_llm([{
            "name": "test_calculate_boundary",
            "code": "def test_calculate_boundary():\n    assert calculate(0, 0) == 0",
            "description": "Catches off-by-one when inputs are zero",
            "severity": "high",
        }])

        tests = generate_catching_tests([func], [mutant], llm, max_tests=5)
        assert len(tests) == 1
        assert tests[0].name == "test_calculate_boundary"
        assert tests[0].severity == Severity.HIGH
        assert tests[0].target_function == "calculate"
        assert tests[0].framework == TestFramework.PYTEST

    def test_empty_functions(self):
        llm = _mock_llm([])
        tests = generate_catching_tests([], [], llm)
        assert tests == []
        llm.call_json.assert_not_called()

    def test_js_framework_detection(self, js_function):
        llm = _mock_llm([{
            "name": "test_greet_default",
            "code": 'test("greet default", () => { expect(greet()).toBe("Hello World"); })',
            "description": "Tests default parameter",
            "severity": "medium",
        }])
        tests = generate_catching_tests([js_function], [], llm, framework=None)
        assert tests[0].framework == TestFramework.JEST

    def test_explicit_framework_override(self, sample_function):
        llm = _mock_llm([{
            "name": "test_x",
            "code": "test code",
            "description": "desc",
            "severity": "low",
        }])
        tests = generate_catching_tests(
            [sample_function], [], llm, framework=TestFramework.VITEST
        )
        assert tests[0].framework == TestFramework.VITEST

    def test_invalid_severity_falls_back(self, sample_function):
        llm = _mock_llm([{
            "name": "test_x",
            "code": "code",
            "description": "desc",
            "severity": "INVALID",
        }])
        tests = generate_catching_tests([sample_function], [], llm)
        assert tests[0].severity == Severity.MEDIUM

    def test_empty_code_skipped(self, sample_function):
        llm = _mock_llm([{
            "name": "test_empty",
            "code": "",
            "description": "desc",
            "severity": "high",
        }])
        tests = generate_catching_tests([sample_function], [], llm)
        assert tests == []

    def test_llm_exception_handled(self, sample_function):
        llm = MagicMock(spec=LLMClient)
        llm.call_json.side_effect = Exception("API down")
        llm.stats = {"calls": 0, "tokens": 0}
        tests = generate_catching_tests([sample_function], [], llm)
        assert tests == []

    def test_llm_returns_dict_with_tests_key(self, sample_function):
        llm = _mock_llm({
            "tests": [{
                "name": "test_from_dict",
                "code": "assert True",
                "description": "test",
                "severity": "medium",
            }]
        })
        tests = generate_catching_tests([sample_function], [], llm)
        assert len(tests) == 1

    def test_no_mutants_still_generates(self, sample_function):
        llm = _mock_llm([{
            "name": "test_no_mutant",
            "code": "assert True",
            "description": "From diff only",
            "severity": "medium",
        }])
        tests = generate_catching_tests([sample_function], [], llm)
        assert len(tests) == 1
        assert tests[0].mutant is None

    def test_mutant_association(self, sample_function):
        mutant = Mutant(
            id="m1", function=sample_function,
            mutant_type=MutantType.OPERATOR_SWAP,
            description="swap", mutated_code="code", original_code="orig",
        )
        llm = _mock_llm([{
            "name": "test_with_mutant",
            "code": "assert True",
            "description": "test",
            "severity": "high",
        }])
        tests = generate_catching_tests([sample_function], [mutant], llm)
        assert tests[0].mutant is mutant


class TestFormatMutants:
    def test_empty_list(self):
        result = _format_mutants([])
        assert "No mutants" in result

    def test_formats_mutants(self):
        func = FunctionChange(
            name="f", file_path="f.py", language=Language.PYTHON,
            start_line=1, end_line=1, old_source="", new_source="",
        )
        mutant = Mutant(
            id="m1", function=func, mutant_type=MutantType.OPERATOR_SWAP,
            description="Changed + to -", mutated_code="return a - b",
            original_code="return a + b",
        )
        result = _format_mutants([mutant])
        assert "operator_swap" in result
        assert "Changed + to -" in result
        assert "return a - b" in result

    def test_truncates_long_code(self):
        func = FunctionChange(
            name="f", file_path="f.py", language=Language.PYTHON,
            start_line=1, end_line=1, old_source="", new_source="",
        )
        mutant = Mutant(
            id="m1", function=func, mutant_type=MutantType.OPERATOR_SWAP,
            description="t", mutated_code="x" * 1000, original_code="y",
        )
        result = _format_mutants([mutant])
        assert len(result) < 1000  # Truncated to 500 in code block
