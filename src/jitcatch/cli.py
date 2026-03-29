"""CLI interface for JiTCatch."""

from __future__ import annotations

import logging
import os
import sys

import click

from . import __version__


@click.group()
@click.version_option(__version__, prog_name="jitcatch")
@click.option("-v", "--verbose", is_flag=True, help="Enable verbose output")
def main(verbose: bool) -> None:
    """JiTCatch — AI-powered catching test generator.

    Generates tests designed to FAIL on code changes, catching bugs
    before code review. Inspired by Meta's JiTTests (FSE 2026).
    """
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


@main.command()
@click.option("--diff-file", required=True, help="Path to the diff/patch file")
@click.option("--repo-path", default=".", help="Path to the git repository")
@click.option("--provider", default="claude", type=click.Choice(["claude", "openai"]),
              help="LLM provider")
@click.option("--api-key", envvar="JITCATCH_API_KEY", help="LLM API key")
@click.option("--model", envvar="JITCATCH_MODEL", default="", help="Model name override")
@click.option("--language", default="auto",
              type=click.Choice(["auto", "python", "javascript", "typescript"]),
              help="Programming language")
@click.option("--test-framework", default="auto",
              type=click.Choice(["auto", "pytest", "jest", "vitest"]),
              help="Test framework")
@click.option("--max-mutants", default=3, type=int,
              help="Max mutants per function")
@click.option("--max-tests", default=10, type=int,
              help="Max catching tests to generate")
@click.option("--confidence-threshold", default=0.7, type=float,
              help="Minimum confidence to report (0.0-1.0)")
@click.option("--comment-on-pr", is_flag=True, help="Post results as PR comment")
@click.option("--pr-number", default=0, type=int, help="PR number for commenting")
@click.option("--repo-name", default="", help="GitHub repo name (owner/repo)")
@click.option("--output-json", default="", help="Path to save JSON report")
@click.option("--timeout", default=300, type=int, help="Test execution timeout (seconds)")
def run(
    diff_file: str,
    repo_path: str,
    provider: str,
    api_key: str,
    model: str,
    language: str,
    test_framework: str,
    max_mutants: int,
    max_tests: int,
    confidence_threshold: float,
    comment_on_pr: bool,
    pr_number: int,
    repo_name: str,
    output_json: str,
    timeout: int,
) -> None:
    """Run the JiTCatch pipeline on a diff."""
    from .core import run_pipeline
    from .models import Config

    if not api_key:
        # Try environment variables
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            api_key = os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            click.echo("Error: No API key provided. Set JITCATCH_API_KEY or --api-key", err=True)
            sys.exit(1)

    config = Config(
        llm_provider=provider,
        api_key=api_key,
        model=model,
        language=language,
        test_framework=test_framework,
        max_mutants=max_mutants,
        max_tests=max_tests,
        confidence_threshold=confidence_threshold,
        timeout_seconds=timeout,
        repo_path=repo_path,
        diff_file=diff_file,
        comment_on_pr=comment_on_pr,
        pr_number=pr_number,
        repo_name=repo_name,
        github_token=os.environ.get("GITHUB_TOKEN", ""),
        output_json=output_json,
    )

    report = run_pipeline(config)

    if report.bugs_found > 0:
        sys.exit(1)


@main.command()
@click.argument("repo_path", default=".")
@click.option("--provider", default="claude", type=click.Choice(["claude", "openai"]))
@click.option("--api-key", envvar="JITCATCH_API_KEY")
@click.option("--max-mutants", default=3, type=int)
@click.option("--max-tests", default=10, type=int)
def check(
    repo_path: str,
    provider: str,
    api_key: str,
    max_mutants: int,
    max_tests: int,
) -> None:
    """Quick check — run JiTCatch on uncommitted changes."""
    import subprocess
    import tempfile
    from pathlib import Path

    from .core import run_pipeline
    from .models import Config

    if not api_key:
        api_key = os.environ.get("ANTHROPIC_API_KEY", "") or os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            click.echo("Error: No API key. Set JITCATCH_API_KEY.", err=True)
            sys.exit(1)

    # Get diff of staged + unstaged changes
    result = subprocess.run(
        ["git", "diff", "HEAD"],
        cwd=repo_path,
        capture_output=True,
        text=True,
    )

    if not result.stdout.strip():
        click.echo("No changes detected.")
        return

    # Write diff to temp file
    tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".patch", delete=False)
    tmp.write(result.stdout)
    tmp.close()

    config = Config(
        llm_provider=provider,
        api_key=api_key,
        max_mutants=max_mutants,
        max_tests=max_tests,
        repo_path=repo_path,
        diff_file=tmp.name,
    )

    try:
        report = run_pipeline(config)
    finally:
        Path(tmp.name).unlink(missing_ok=True)

    if report.bugs_found > 0:
        sys.exit(1)


@main.command()
def info() -> None:
    """Show JiTCatch information and configuration."""
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table

    console = Console()

    info_table = Table(show_header=False, box=None)
    info_table.add_column("Key", style="bold cyan")
    info_table.add_column("Value")
    info_table.add_row("Version", __version__)
    info_table.add_row("Python", sys.version.split()[0])
    info_table.add_row("Claude API key", "set" if os.environ.get("ANTHROPIC_API_KEY") else "not set")
    info_table.add_row("OpenAI API key", "set" if os.environ.get("OPENAI_API_KEY") else "not set")
    info_table.add_row("GitHub token", "set" if os.environ.get("GITHUB_TOKEN") else "not set")

    # Check optional deps
    for pkg in ["anthropic", "openai", "tree_sitter", "tree_sitter_python", "tree_sitter_javascript"]:
        try:
            __import__(pkg)
            info_table.add_row(f"  {pkg}", "[green]installed[/]")
        except ImportError:
            info_table.add_row(f"  {pkg}", "[dim]not installed[/]")

    console.print(Panel(info_table, title="JiTCatch Info", border_style="cyan"))


if __name__ == "__main__":
    main()
