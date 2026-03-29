"""Tests for the reporter module."""

import json
import tempfile
from pathlib import Path

import pytest

from jitcatch.models import CatchingTest, CatchReport, Severity
from jitcatch.reporter import (
    build_report,
    report_to_console,
    save_report_json,
    _build_pr_comment,
    _report_plain,
)


def _make_catching_test(
    name: str = "test_catch_bug",
    confidence: float = 0.85,
    severity: Severity = Severity.HIGH,
    is_tp: bool = True,
) -> CatchingTest:
    return CatchingTest(
        id="t1",
        name=name,
        code="def test_catch():\n    assert foo(1) == 2",
        target_function="foo",
        target_file="src/foo.py",
        severity=severity,
        confidence=confidence,
        is_true_positive=is_tp,
        parent_passed=True,
        current_failed=True,
        description="Catches off-by-one in foo",
        current_output="AssertionError: assert 3 == 2",
    )


class TestBuildReport:
    def test_empty_tests(self):
        report = build_report([], 0.7, 1.0, 0, 0)
        assert report.bugs_found == 0
        assert report.catches == []

    def test_with_true_positive(self):
        test = _make_catching_test()
        report = build_report([test], 0.7, 2.5, 5, 1000)
        assert report.bugs_found == 1
        assert report.true_positives == 1
        assert report.false_positives == 0
        assert report.duration_seconds == 2.5

    def test_below_threshold_filtered(self):
        test = _make_catching_test(confidence=0.5)
        report = build_report([test], 0.7, 1.0, 3, 500)
        assert report.bugs_found == 0
        assert report.false_positives == 1

    def test_not_true_positive_filtered(self):
        test = _make_catching_test(is_tp=False)
        report = build_report([test], 0.7, 1.0, 3, 500)
        assert report.bugs_found == 0

    def test_non_catching_tests_ignored(self):
        test = CatchingTest(
            id="t1",
            name="test_pass",
            code="assert True",
            target_function="bar",
            target_file="bar.py",
            parent_passed=True,
            current_failed=False,
        )
        report = build_report([test], 0.7, 1.0, 2, 300)
        assert report.bugs_found == 0
        assert report.tests_generated == 1


class TestReportToConsole:
    def test_no_bugs(self):
        report = CatchReport()
        output = report_to_console(report)
        assert "No bugs" in output or "0" in output

    def test_with_bugs(self):
        test = _make_catching_test()
        report = CatchReport(bugs_found=1, catches=[test])
        output = report_to_console(report)
        assert "1" in output


class TestPlainReport:
    def test_no_bugs(self):
        report = CatchReport()
        output = _report_plain(report)
        assert "0 potential bug" in output

    def test_with_bugs(self):
        test = _make_catching_test()
        report = CatchReport(bugs_found=1, catches=[test])
        output = _report_plain(report)
        assert "1 potential bug" in output
        assert "foo" in output
        assert "src/foo.py" in output


class TestPRComment:
    def test_no_bugs_comment(self):
        report = CatchReport()
        comment = _build_pr_comment(report)
        assert "No bugs" in comment

    def test_bugs_comment(self):
        test = _make_catching_test()
        report = CatchReport(
            bugs_found=1,
            tests_generated=5,
            true_positives=1,
            false_positives=2,
            catches=[test],
            duration_seconds=15.3,
        )
        comment = _build_pr_comment(report)
        assert "1 potential bug" in comment
        assert "foo" in comment
        assert "src/foo.py" in comment
        assert "HIGH" in comment
        assert "85%" in comment
        assert "JiTCatch" in comment

    def test_comment_contains_test_code(self):
        test = _make_catching_test()
        report = CatchReport(bugs_found=1, catches=[test])
        comment = _build_pr_comment(report)
        assert "assert foo(1) == 2" in comment

    def test_comment_contains_failure_output(self):
        test = _make_catching_test()
        report = CatchReport(bugs_found=1, catches=[test])
        comment = _build_pr_comment(report)
        assert "AssertionError" in comment


class TestSaveReportJson:
    def test_save_and_load(self):
        test = _make_catching_test()
        report = CatchReport(bugs_found=1, catches=[test], duration_seconds=5.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            path = str(Path(tmpdir) / "report.json")
            save_report_json(report, path)

            loaded = json.loads(Path(path).read_text())
            assert loaded["bugs_found"] == 1
            assert len(loaded["catches"]) == 1
            assert loaded["duration_seconds"] == 5.0

    def test_save_creates_parent_dirs(self):
        report = CatchReport()
        with tempfile.TemporaryDirectory() as tmpdir:
            path = str(Path(tmpdir) / "sub" / "dir" / "report.json")
            save_report_json(report, path)
            assert Path(path).exists()
