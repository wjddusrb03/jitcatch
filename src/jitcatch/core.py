"""Core pipeline — orchestrates the full JiTCatch workflow."""

from __future__ import annotations

import logging
import time

from .assessors import assess_tests
from .executors import execute_tests
from .generators import generate_catching_tests, generate_mutants
from .llm_client import LLMClient
from .models import CatchReport, Config, TestFramework
from .parsers import extract_functions, parse_diff, parse_diff_file
from .reporter import build_report, report_to_console, report_to_github_pr, save_report_json

logger = logging.getLogger(__name__)


def run_pipeline(config: Config) -> CatchReport:
    """Run the full JiTCatch pipeline.

    Pipeline:
        1. Parse diff → FileChanges
        2. Extract functions → FunctionChanges (AST-based)
        3. Generate mutants → Mutants (LLM)
        4. Generate catching tests → CatchingTests (LLM)
        5. Execute tests (parent vs current)
        6. Assess results (3-layer filter)
        7. Report findings
    """
    start_time = time.time()

    # Initialize LLM client
    llm = LLMClient(config=config)

    # ── Step 1: Parse diff ──
    logger.info("Step 1/6: Parsing diff...")
    if config.diff_file:
        changes = parse_diff_file(config.diff_file)
    else:
        logger.error("No diff file provided")
        return CatchReport()

    if not changes:
        logger.info("No relevant code changes found in diff")
        return CatchReport(duration_seconds=time.time() - start_time)

    logger.info(f"  Found {len(changes)} changed files")

    # ── Step 2: Extract functions ──
    logger.info("Step 2/6: Extracting changed functions...")
    functions = extract_functions(changes, config.repo_path)

    if not functions:
        logger.info("No changed functions found")
        return CatchReport(duration_seconds=time.time() - start_time)

    logger.info(f"  Found {len(functions)} changed functions")

    # ── Step 3: Generate mutants ──
    logger.info("Step 3/6: Generating mutants...")
    mutants = generate_mutants(
        functions, llm, max_mutants_per_function=config.max_mutants
    )
    logger.info(f"  Generated {len(mutants)} mutants")

    # ── Step 4: Generate catching tests ──
    logger.info("Step 4/6: Generating catching tests...")
    framework = config.get_framework()
    if framework is None:
        # Auto-detect from first function's language
        lang = functions[0].language
        framework = TestFramework.default_for(lang)

    tests = generate_catching_tests(
        functions, mutants, llm,
        framework=framework,
        max_tests=config.max_tests,
    )
    logger.info(f"  Generated {len(tests)} catching tests")

    # ── Step 5: Execute tests ──
    logger.info("Step 5/6: Executing tests (parent vs current)...")
    tests = execute_tests(tests, config.repo_path, timeout=config.timeout_seconds)

    catching_count = sum(1 for t in tests if t.is_catching)
    logger.info(f"  {catching_count} tests are catching (pass on parent, fail on current)")

    # ── Step 6: Assess results ──
    logger.info("Step 6/6: Assessing results (3-layer filter)...")
    tests = assess_tests(tests, llm, config.confidence_threshold)

    # ── Build report ──
    duration = time.time() - start_time
    report = build_report(
        tests=tests,
        confidence_threshold=config.confidence_threshold,
        duration=duration,
        llm_calls=llm.stats["calls"],
        llm_tokens=llm.stats["tokens"],
    )

    # ── Output ──
    console_output = report_to_console(report)
    print(console_output)

    if config.output_json:
        save_report_json(report, config.output_json)

    if config.comment_on_pr and config.pr_number and config.repo_name:
        report_to_github_pr(
            report, config.repo_name, config.pr_number, config.github_token
        )

    return report


def run_on_diff_string(
    diff_text: str,
    repo_path: str = ".",
    api_key: str = "",
    provider: str = "claude",
    **kwargs,
) -> CatchReport:
    """Convenience function to run pipeline on a diff string."""
    import tempfile
    from pathlib import Path

    # Write diff to temp file
    tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".patch", delete=False)
    tmp.write(diff_text)
    tmp.close()

    config = Config(
        llm_provider=provider,
        api_key=api_key,
        diff_file=tmp.name,
        repo_path=repo_path,
        **kwargs,
    )

    try:
        return run_pipeline(config)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
