"""Tests for CLI interface."""

import pytest
from click.testing import CliRunner

from jitcatch.cli import main


@pytest.fixture
def runner():
    return CliRunner()


class TestCLI:
    def test_version(self, runner):
        result = runner.invoke(main, ["--version"])
        assert result.exit_code == 0
        assert "1.0.0" in result.output

    def test_help(self, runner):
        result = runner.invoke(main, ["--help"])
        assert result.exit_code == 0
        assert "JiTCatch" in result.output
        assert "catching test" in result.output.lower()

    def test_run_help(self, runner):
        result = runner.invoke(main, ["run", "--help"])
        assert result.exit_code == 0
        assert "--diff-file" in result.output
        assert "--provider" in result.output
        assert "--language" in result.output

    def test_check_help(self, runner):
        result = runner.invoke(main, ["check", "--help"])
        assert result.exit_code == 0

    def test_info_command(self, runner):
        result = runner.invoke(main, ["info"])
        assert result.exit_code == 0
        assert "JiTCatch" in result.output

    def test_run_without_api_key(self, runner, tmp_path, monkeypatch):
        monkeypatch.delenv("JITCATCH_API_KEY", raising=False)
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)

        diff_file = tmp_path / "test.patch"
        diff_file.write_text("diff --git a/test.py b/test.py")

        result = runner.invoke(main, [
            "run", "--diff-file", str(diff_file),
        ])
        assert result.exit_code != 0
        assert "API key" in result.output or "api key" in result.output.lower() or result.exit_code == 1

    def test_run_with_empty_diff(self, runner, tmp_path, monkeypatch):
        monkeypatch.setenv("JITCATCH_API_KEY", "test-key")

        diff_file = tmp_path / "empty.patch"
        diff_file.write_text("")

        result = runner.invoke(main, [
            "run", "--diff-file", str(diff_file),
        ])
        # Should exit 0 (no bugs found in empty diff)
        assert result.exit_code == 0
