"""Comprehensive tests for test executor — subprocess mocking, git operations."""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch, call

import pytest

from jitcatch.executors.executor import (
    execute_tests,
    _cleanup_test_file,
    _get_env,
    _run_test,
    _write_test_file,
)
from jitcatch.models import CatchingTest, TestFramework


# ══════════════════════════════════════════════════════════════════
# Fixtures
# ══════════════════════════════════════════════════════════════════

def _make_test(
    name: str = "test_example",
    code: str = "def test_example():\n    assert 1 == 1",
    framework: TestFramework = TestFramework.PYTEST,
) -> CatchingTest:
    return CatchingTest(
        id="t1", name=name, code=code,
        target_function="example", target_file="src/example.py",
        framework=framework,
    )


# ══════════════════════════════════════════════════════════════════
# _write_test_file
# ══════════════════════════════════════════════════════════════════

class TestWriteTestFile:
    def test_pytest_creates_py_file(self, tmp_path):
        test = _make_test(framework=TestFramework.PYTEST)
        result = _write_test_file(test, str(tmp_path))
        assert result is not None
        assert result.endswith(".py")
        assert "test_jitcatch_" in Path(result).name
        content = Path(result).read_text()
        assert "assert 1 == 1" in content
        Path(result).unlink()

    def test_jest_creates_test_js(self, tmp_path):
        test = _make_test(framework=TestFramework.JEST, code="test('x', () => {})")
        result = _write_test_file(test, str(tmp_path))
        assert result is not None
        assert result.endswith(".test.js")
        Path(result).unlink()

    def test_prefers_tests_directory(self, tmp_path):
        tests_dir = tmp_path / "tests"
        tests_dir.mkdir()
        test = _make_test()
        result = _write_test_file(test, str(tmp_path))
        assert result is not None
        assert "tests" in result
        Path(result).unlink()

    def test_falls_back_to_test_directory(self, tmp_path):
        test_dir = tmp_path / "test"
        test_dir.mkdir()
        test = _make_test()
        result = _write_test_file(test, str(tmp_path))
        assert result is not None
        Path(result).unlink()

    def test_falls_back_to_root(self, tmp_path):
        test = _make_test()
        result = _write_test_file(test, str(tmp_path))
        assert result is not None
        Path(result).unlink()

    def test_write_failure_returns_none(self):
        test = _make_test()
        result = _write_test_file(test, "/nonexistent/path/that/doesnt/exist")
        assert result is None


# ══════════════════════════════════════════════════════════════════
# _run_test
# ══════════════════════════════════════════════════════════════════

class TestRunTest:
    @patch("subprocess.run")
    def test_pytest_pass(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(returncode=0, stdout="PASSED", stderr="")
        passed, output = _run_test("test.py", TestFramework.PYTEST, str(tmp_path), 60)
        assert passed is True
        assert "PASSED" in output
        cmd = mock_run.call_args[0][0]
        assert "pytest" in " ".join(cmd)

    @patch("subprocess.run")
    def test_pytest_fail(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(returncode=1, stdout="FAILED", stderr="AssertionError")
        passed, output = _run_test("test.py", TestFramework.PYTEST, str(tmp_path), 60)
        assert passed is False

    @patch("subprocess.run")
    def test_jest_command(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(returncode=0, stdout="pass", stderr="")
        _run_test("test.js", TestFramework.JEST, str(tmp_path), 60)
        cmd = mock_run.call_args[0][0]
        assert "jest" in " ".join(cmd)

    @patch("subprocess.run")
    def test_vitest_command(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(returncode=0, stdout="pass", stderr="")
        _run_test("test.js", TestFramework.VITEST, str(tmp_path), 60)
        cmd = mock_run.call_args[0][0]
        assert "vitest" in " ".join(cmd)

    @patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="x", timeout=10))
    def test_timeout(self, mock_run, tmp_path):
        passed, output = _run_test("test.py", TestFramework.PYTEST, str(tmp_path), 10)
        assert passed is False
        assert "timed out" in output.lower()

    @patch("subprocess.run", side_effect=FileNotFoundError("pytest not found"))
    def test_runner_not_found(self, mock_run, tmp_path):
        passed, output = _run_test("test.py", TestFramework.PYTEST, str(tmp_path), 60)
        assert passed is False
        assert "not found" in output.lower()

    @patch("subprocess.run", side_effect=OSError("Permission denied"))
    def test_os_error(self, mock_run, tmp_path):
        passed, output = _run_test("test.py", TestFramework.PYTEST, str(tmp_path), 60)
        assert passed is False
        assert "error" in output.lower()


# ══════════════════════════════════════════════════════════════════
# execute_tests (integration with mocked subprocess)
# ══════════════════════════════════════════════════════════════════

class TestExecuteTests:
    def test_empty_list(self, tmp_path):
        result = execute_tests([], str(tmp_path))
        assert result == []

    @patch("jitcatch.executors.executor._run_on_parent")
    @patch("jitcatch.executors.executor._run_test")
    @patch("jitcatch.executors.executor._write_test_file")
    def test_catching_test_detected(self, mock_write, mock_run, mock_parent, tmp_path):
        mock_write.return_value = str(tmp_path / "test.py")
        mock_run.return_value = (False, "AssertionError")  # Fails on current
        mock_parent.return_value = (True, "PASSED")        # Passes on parent

        test = _make_test()
        result = execute_tests([test], str(tmp_path))

        assert result[0].is_catching is True
        assert result[0].current_failed is True
        assert result[0].parent_passed is True

    @patch("jitcatch.executors.executor._run_test")
    @patch("jitcatch.executors.executor._write_test_file")
    def test_not_catching_passes_on_current(self, mock_write, mock_run, tmp_path):
        mock_write.return_value = str(tmp_path / "test.py")
        mock_run.return_value = (True, "PASSED")  # Passes on current

        test = _make_test()
        result = execute_tests([test], str(tmp_path))

        assert result[0].is_catching is False
        assert result[0].current_failed is False

    @patch("jitcatch.executors.executor._run_on_parent")
    @patch("jitcatch.executors.executor._run_test")
    @patch("jitcatch.executors.executor._write_test_file")
    def test_not_catching_both_fail(self, mock_write, mock_run, mock_parent, tmp_path):
        mock_write.return_value = str(tmp_path / "test.py")
        mock_run.return_value = (False, "FAILED")   # Fails on current
        mock_parent.return_value = (False, "FAILED") # Also fails on parent

        test = _make_test()
        result = execute_tests([test], str(tmp_path))

        assert result[0].is_catching is False

    @patch("jitcatch.executors.executor._write_test_file")
    def test_write_failure_skips_test(self, mock_write, tmp_path):
        mock_write.return_value = None  # Write failed

        test = _make_test()
        result = execute_tests([test], str(tmp_path))
        assert result[0].current_failed is None


# ══════════════════════════════════════════════════════════════════
# _cleanup_test_file
# ══════════════════════════════════════════════════════════════════

class TestCleanupTestFile:
    def test_cleanup_existing_file(self, tmp_path):
        f = tmp_path / "test.py"
        f.write_text("pass")
        _cleanup_test_file(str(f))
        assert not f.exists()

    def test_cleanup_nonexistent_file(self):
        _cleanup_test_file("/nonexistent/file.py")  # Should not raise

    def test_cleanup_none(self):
        _cleanup_test_file(None)  # Should not raise


# ══════════════════════════════════════════════════════════════════
# _get_env
# ══════════════════════════════════════════════════════════════════

class TestGetEnv:
    def test_includes_pythonpath(self, tmp_path):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        env = _get_env(str(tmp_path))
        assert str(src_dir) in env.get("PYTHONPATH", "")

    def test_no_src_directory(self, tmp_path):
        env = _get_env(str(tmp_path))
        assert str(tmp_path) in env.get("PYTHONPATH", "")

    def test_preserves_existing_env(self, tmp_path):
        env = _get_env(str(tmp_path))
        assert "PATH" in env  # Standard env var preserved
