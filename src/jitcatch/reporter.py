"""Reporter — posts catching test results to GitHub PRs and console."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from .models import CatchReport, CatchingTest, Severity

logger = logging.getLogger(__name__)

SEVERITY_ICONS = {
    Severity.CRITICAL: "\U0001f534",  # red circle
    Severity.HIGH: "\U0001f7e0",      # orange circle
    Severity.MEDIUM: "\U0001f7e1",    # yellow circle
    Severity.LOW: "\U0001f535",       # blue circle
}


def build_report(
    tests: list[CatchingTest],
    confidence_threshold: float,
    duration: float,
    llm_calls: int,
    llm_tokens: int,
) -> CatchReport:
    """Build a CatchReport from executed and assessed tests."""
    true_positives = [
        t for t in tests
        if t.is_catching and t.is_true_positive and t.confidence >= confidence_threshold
    ]
    false_positives = [
        t for t in tests
        if t.is_catching and (not t.is_true_positive or t.confidence < confidence_threshold)
    ]

    return CatchReport(
        bugs_found=len(true_positives),
        tests_generated=len(tests),
        tests_executed=sum(1 for t in tests if t.current_failed is not None),
        true_positives=len(true_positives),
        false_positives=len(false_positives),
        catches=true_positives,
        duration_seconds=duration,
        llm_calls=llm_calls,
        llm_tokens_used=llm_tokens,
    )


def report_to_console(report: CatchReport) -> str:
    """Generate a rich console report."""
    try:
        from rich.console import Console
        from rich.panel import Panel
        from rich.table import Table

        console = Console(record=True)

        # Header
        if report.bugs_found > 0:
            title = f"[bold red]JiTCatch: {report.bugs_found} potential bug(s) found[/]"
        else:
            title = "[bold green]JiTCatch: No bugs detected[/]"

        # Stats table
        stats = Table(show_header=False, box=None, padding=(0, 2))
        stats.add_column("Key", style="dim")
        stats.add_column("Value")
        stats.add_row("Tests generated", str(report.tests_generated))
        stats.add_row("Tests executed", str(report.tests_executed))
        stats.add_row("Catching tests", str(report.true_positives + report.false_positives))
        stats.add_row("True positives", f"[bold]{report.true_positives}[/]")
        stats.add_row("False positives filtered", str(report.false_positives))
        stats.add_row("Duration", f"{report.duration_seconds:.1f}s")
        stats.add_row("LLM calls", str(report.llm_calls))

        console.print(Panel(stats, title=title, border_style="red" if report.bugs_found else "green"))

        # Bug details
        for i, catch in enumerate(report.catches, 1):
            icon = SEVERITY_ICONS.get(catch.severity, "\u26a0\ufe0f")
            bug_table = Table(show_header=False, box=None, padding=(0, 2))
            bug_table.add_column("Key", style="dim")
            bug_table.add_column("Value")
            bug_table.add_row("File", catch.target_file)
            bug_table.add_row("Function", catch.target_function)
            bug_table.add_row("Severity", catch.severity.value.upper())
            bug_table.add_row("Confidence", f"{catch.confidence:.0%}")
            bug_table.add_row("Description", catch.description)

            console.print(Panel(
                bug_table,
                title=f"{icon} Bug {i}: {catch.name}",
                border_style="yellow",
            ))

        return console.export_text()

    except ImportError:
        return _report_plain(report)


def _report_plain(report: CatchReport) -> str:
    """Plain text report fallback."""
    lines = [
        f"JiTCatch Results: {report.bugs_found} potential bug(s) found",
        f"  Tests generated: {report.tests_generated}",
        f"  Tests executed: {report.tests_executed}",
        f"  True positives: {report.true_positives}",
        f"  Duration: {report.duration_seconds:.1f}s",
        "",
    ]
    for i, catch in enumerate(report.catches, 1):
        lines.extend([
            f"Bug {i}: {catch.name}",
            f"  File: {catch.target_file}",
            f"  Function: {catch.target_function}",
            f"  Severity: {catch.severity.value}",
            f"  Confidence: {catch.confidence:.0%}",
            f"  Description: {catch.description}",
            "",
        ])
    return "\n".join(lines)


def report_to_github_pr(
    report: CatchReport,
    repo_name: str,
    pr_number: int,
    github_token: str | None = None,
) -> bool:
    """Post the report as a GitHub PR comment."""
    token = github_token or os.environ.get("GITHUB_TOKEN", "")
    if not token:
        logger.warning("No GitHub token available, skipping PR comment")
        return False

    body = _build_pr_comment(report)

    try:
        import httpx

        url = f"https://api.github.com/repos/{repo_name}/issues/{pr_number}/comments"
        response = httpx.post(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github.v3+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            json={"body": body},
            timeout=30.0,
        )
        response.raise_for_status()
        logger.info(f"Posted PR comment to {repo_name}#{pr_number}")
        return True

    except Exception as e:
        logger.error(f"Failed to post PR comment: {e}")
        return False


def _build_pr_comment(report: CatchReport) -> str:
    """Build markdown for a GitHub PR comment."""
    lines: list[str] = []

    if report.bugs_found > 0:
        lines.append(
            f"## \U0001f3af JiTCatch: {report.bugs_found} potential bug(s) found\n"
        )
    else:
        lines.append("## \u2705 JiTCatch: No bugs detected\n")

    lines.append(
        f"| Metric | Value |\n|---|---|\n"
        f"| Tests generated | {report.tests_generated} |\n"
        f"| Catching tests | {report.true_positives} |\n"
        f"| False positives filtered | {report.false_positives} |\n"
        f"| Duration | {report.duration_seconds:.1f}s |\n"
    )

    for i, catch in enumerate(report.catches, 1):
        icon = SEVERITY_ICONS.get(catch.severity, "\u26a0\ufe0f")
        lines.append(f"\n### {icon} Bug {i}: `{catch.target_function}` in `{catch.target_file}`\n")
        lines.append(f"**Severity**: {catch.severity.value.upper()}")
        lines.append(f"**Confidence**: {catch.confidence:.0%}")
        lines.append(f"**Description**: {catch.description}\n")
        lines.append(f"<details>\n<summary>Generated catching test</summary>\n")

        lang = "python" if catch.target_file.endswith(".py") else "javascript"
        lines.append(f"```{lang}\n{catch.code}\n```\n")
        lines.append("</details>\n")

        if catch.current_output:
            lines.append(f"<details>\n<summary>Failure output</summary>\n")
            lines.append(f"```\n{catch.current_output[:2000]}\n```\n")
            lines.append("</details>\n")

    lines.append(
        "\n---\n*Generated by [JiTCatch](https://github.com/wjddusrb03/jitcatch) — "
        "AI-powered catching tests inspired by Meta's JiTTests (FSE 2026)*"
    )

    return "\n".join(lines)


def save_report_json(report: CatchReport, output_path: str) -> None:
    """Save report as JSON file."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    logger.info(f"Report saved to {output_path}")
