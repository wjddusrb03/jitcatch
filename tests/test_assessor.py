"""Comprehensive tests for the 3-layer assessor pipeline."""

from unittest.mock import MagicMock

import pytest

from jitcatch.assessors.assessor import (
    _build_reason,
    _layer1_rubfake,
    _layer2_tp_prob,
    _layer3_semantic,
    assess_tests,
)
from jitcatch.llm_client import LLMClient
from jitcatch.models import AssessmentResult, CatchingTest, Config, Severity


# ══════════════════════════════════════════════════════════════════
# Helpers
# ══════════════════════════════════════════════════════════════════

def _make_catching_test(
    code: str = "def test_x():\n    assert calculate(1, 2) == 3",
    output: str = "",
    name: str = "test_x",
) -> CatchingTest:
    return CatchingTest(
        id="t1", name=name, code=code,
        target_function="calculate", target_file="src/calc.py",
        parent_passed=True, current_failed=True,
        current_output=output, description="Test catches regression",
    )


def _make_non_catching_test() -> CatchingTest:
    return CatchingTest(
        id="t2", name="test_pass", code="assert True",
        target_function="foo", target_file="foo.py",
        parent_passed=True, current_failed=False,
    )


def _mock_llm_json(response_data):
    llm = MagicMock(spec=LLMClient)
    llm.call_json.return_value = response_data
    return llm


# ══════════════════════════════════════════════════════════════════
# Layer 1: RubFake (Rule-Based)
# ══════════════════════════════════════════════════════════════════

class TestLayer1RubFake:
    def test_clean_test_passes(self):
        test = _make_catching_test("def test_x():\n    assert calculate(1, 2) == 3")
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert result.rule_based_pass is True
        assert len(result.rule_based_reasons) == 0

    # ── Critical anti-patterns (instant rejection) ──

    @pytest.mark.parametrize("code,pattern", [
        ("os.system('ls')", "os.system"),
        ("subprocess.call(['rm'])", "subprocess.call"),
        ("exec('import os')", "exec"),
        ("eval('1+1')", "eval"),
    ])
    def test_critical_code_execution(self, code, pattern):
        test = _make_catching_test(code)
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert result.rule_based_pass is False
        assert any("DANGEROUS" in r or "CRITICAL" in r for r in result.rule_based_reasons)

    @pytest.mark.parametrize("code", [
        "shutil.rmtree('/tmp/test')",
        "os.system('rm -rf /')",
    ])
    def test_critical_file_deletion(self, code):
        test = _make_catching_test(code)
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert result.rule_based_pass is False

    @pytest.mark.parametrize("code", [
        "cursor.execute('DROP TABLE users')",
        "db.execute('DELETE FROM orders')",
        "conn.execute('TRUNCATE users')",
    ])
    def test_critical_database_operations(self, code):
        test = _make_catching_test(code)
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert result.rule_based_pass is False

    # ── Standard anti-patterns (warnings) ──

    def test_mock_usage_flagged(self):
        test = _make_catching_test("from unittest.mock import patch\n@patch('module.func')")
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert len(result.rule_based_reasons) > 0

    def test_sleep_flagged(self):
        test = _make_catching_test("time.sleep(5)\nassert x == 1")
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert any("timing" in r.lower() or "sleep" in r.lower() for r in result.rule_based_reasons)

    def test_random_flagged(self):
        test = _make_catching_test("x = random.randint(1, 10)")
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert any("deterministic" in r.lower() or "random" in r.lower() for r in result.rule_based_reasons)

    def test_private_access_flagged(self):
        test = _make_catching_test("obj._internal()")
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert any("private" in r.lower() for r in result.rule_based_reasons)

    def test_io_operations_flagged(self):
        test = _make_catching_test("f = open('data.txt')")
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert any("I/O" in r or "flaky" in r.lower() for r in result.rule_based_reasons)

    def test_trivial_assertion_flagged(self):
        for trivial in ["assert True", "assert 1 == 1"]:
            test = _make_catching_test(trivial)
            result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
            assert len(result.rule_based_reasons) > 0

    # ── Infrastructure failures in output ──

    @pytest.mark.parametrize("error_output,keyword", [
        ("ModuleNotFoundError: No module named 'foo'", "module"),
        ("SyntaxError: invalid syntax", "syntax"),
        ("IndentationError: unexpected indent", "indentation"),
        ("ConnectionError: Connection refused", "network"),
        ("FileNotFoundError: [Errno 2]", "file"),
    ])
    def test_infrastructure_errors_rejected(self, error_output, keyword):
        test = _make_catching_test(output=error_output)
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert result.rule_based_pass is False
        assert any("Infrastructure" in r for r in result.rule_based_reasons)

    # ── Warning accumulation ──

    def test_three_plus_warnings_rejected(self):
        code = (
            "from unittest.mock import patch\n"
            "time.sleep(1)\n"
            "x = random.randint(1, 10)\n"
            "obj._private()\n"
        )
        test = _make_catching_test(code)
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert result.rule_based_pass is False
        assert any("too many" in r.lower() for r in result.rule_based_reasons)

    def test_two_warnings_still_pass(self):
        code = "time.sleep(1)\nx = random.randint(1, 10)"
        test = _make_catching_test(code)
        result = _layer1_rubfake(test, AssessmentResult(test_id="t"))
        assert result.rule_based_pass is True
        assert len(result.rule_based_reasons) == 2


# ══════════════════════════════════════════════════════════════════
# Layer 2: TP-Prob (LLM Probability)
# ══════════════════════════════════════════════════════════════════

class TestLayer2TPProb:
    def test_high_score(self):
        test = _make_catching_test()
        llm = _mock_llm_json({"score": 0.92, "reasoning": "Strong regression signal"})
        result = _layer2_tp_prob(test, llm, AssessmentResult(test_id="t"))
        assert result.probability_score == pytest.approx(0.92)

    def test_low_score(self):
        test = _make_catching_test()
        llm = _mock_llm_json({"score": 0.15, "reasoning": "Likely flaky"})
        result = _layer2_tp_prob(test, llm, AssessmentResult(test_id="t"))
        assert result.probability_score == pytest.approx(0.15)

    def test_llm_failure_defaults_to_half(self):
        test = _make_catching_test()
        llm = MagicMock(spec=LLMClient)
        llm.call_json.side_effect = Exception("API error")
        result = _layer2_tp_prob(test, llm, AssessmentResult(test_id="t"))
        assert result.probability_score == 0.5

    def test_missing_score_key(self):
        test = _make_catching_test()
        llm = _mock_llm_json({"reasoning": "no score"})
        result = _layer2_tp_prob(test, llm, AssessmentResult(test_id="t"))
        assert result.probability_score == 0.5  # default from .get("score", 0.5)


# ══════════════════════════════════════════════════════════════════
# Layer 3: Semantic Alignment
# ══════════════════════════════════════════════════════════════════

class TestLayer3Semantic:
    def test_aligned(self):
        test = _make_catching_test()
        llm = _mock_llm_json({"aligned": True, "reason": "Tests actual logic"})
        ar = AssessmentResult(test_id="t", probability_score=0.8)
        result = _layer3_semantic(test, llm, ar)
        assert result.semantic_pass is True
        assert result.semantic_reason == "Tests actual logic"

    def test_misaligned(self):
        test = _make_catching_test()
        llm = _mock_llm_json({"aligned": False, "reason": "Tests implementation detail"})
        ar = AssessmentResult(test_id="t", probability_score=0.8)
        result = _layer3_semantic(test, llm, ar)
        assert result.semantic_pass is False

    def test_skipped_low_probability(self):
        test = _make_catching_test()
        llm = MagicMock(spec=LLMClient)
        ar = AssessmentResult(test_id="t", probability_score=0.2)
        result = _layer3_semantic(test, llm, ar)
        assert result.semantic_pass is False
        llm.call_json.assert_not_called()  # Skipped

    def test_llm_failure_defaults_to_pass(self):
        test = _make_catching_test()
        llm = MagicMock(spec=LLMClient)
        llm.call_json.side_effect = Exception("fail")
        ar = AssessmentResult(test_id="t", probability_score=0.8)
        result = _layer3_semantic(test, llm, ar)
        assert result.semantic_pass is True  # Default on error


# ══════════════════════════════════════════════════════════════════
# assess_tests (integration)
# ══════════════════════════════════════════════════════════════════

class TestAssessTests:
    def test_empty_list(self):
        result = assess_tests([], llm=None, confidence_threshold=0.7)
        assert result == []

    def test_non_catching_tests_skipped(self):
        test = _make_non_catching_test()
        result = assess_tests([test], llm=None, confidence_threshold=0.7)
        assert len(result) == 1
        assert result[0].confidence == 0.0  # Not assessed

    def test_full_pipeline_true_positive(self):
        test = _make_catching_test()
        llm = MagicMock(spec=LLMClient)
        llm.call_json.side_effect = [
            {"score": 0.9, "reasoning": "Real bug"},
            {"aligned": True, "reason": "Aligned"},
        ]
        result = assess_tests([test], llm, confidence_threshold=0.7)
        assert result[0].is_true_positive is True
        assert result[0].confidence >= 0.7

    def test_full_pipeline_false_positive_by_rules(self):
        test = _make_catching_test(code="exec('bad')")
        llm = MagicMock(spec=LLMClient)
        result = assess_tests([test], llm, confidence_threshold=0.7)
        assert result[0].is_true_positive is False
        assert result[0].confidence == 0.0
        llm.call_json.assert_not_called()  # Rejected by Layer 1

    def test_severity_upgrade_high_confidence(self):
        test = _make_catching_test()
        test.severity = Severity.LOW
        llm = MagicMock(spec=LLMClient)
        llm.call_json.side_effect = [
            {"score": 0.95, "reasoning": "Definite bug"},
            {"aligned": True, "reason": "Aligned"},
        ]
        assess_tests([test], llm, confidence_threshold=0.7)
        assert test.severity == Severity.HIGH  # Upgraded from LOW

    def test_mixed_catching_and_non_catching(self):
        catching = _make_catching_test()
        non_catching = _make_non_catching_test()
        llm = MagicMock(spec=LLMClient)
        llm.call_json.side_effect = [
            {"score": 0.85, "reasoning": "Bug"},
            {"aligned": True, "reason": "OK"},
        ]
        result = assess_tests([catching, non_catching], llm, confidence_threshold=0.7)
        assert len(result) == 2
        assert result[0].is_true_positive is True
        assert result[1].confidence == 0.0


# ══════════════════════════════════════════════════════════════════
# _build_reason
# ══════════════════════════════════════════════════════════════════

class TestBuildReason:
    def test_full_reason(self):
        ar = AssessmentResult(
            test_id="t",
            rule_based_reasons=["Warning: sleep"],
            probability_score=0.85,
            semantic_pass=True,
            semantic_reason="Aligned with change",
        )
        reason = _build_reason(ar)
        assert "sleep" in reason
        assert "0.85" in reason
        assert "aligned" in reason.lower()

    def test_no_rules(self):
        ar = AssessmentResult(test_id="t", probability_score=0.5)
        reason = _build_reason(ar)
        assert "0.5" in reason

    def test_semantic_misaligned(self):
        ar = AssessmentResult(
            test_id="t", probability_score=0.8,
            semantic_pass=False, semantic_reason="Unrelated",
        )
        reason = _build_reason(ar)
        assert "misaligned" in reason.lower()
