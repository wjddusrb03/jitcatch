"""Test executor — runs catching tests on parent and current versions."""

from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path

from ..models import CatchingTest, Language, TestFramework

logger = logging.getLogger(__name__)


def execute_tests(
    tests: list[CatchingTest],
    repo_path: str,
    timeout: int = 60,
) -> list[CatchingTest]:
    """Execute catching tests on both parent and current versions.

    For each test:
    1. Run on current version (HEAD) — expecting failure
    2. If it fails, run on parent version (HEAD~1) — expecting pass
    3. If parent passes AND current fails → it's a catching test candidate
    """
    if not tests:
        return tests

    logger.info(f"Executing {len(tests)} catching tests")

    for test in tests:
        logger.debug(f"Executing: {test.name}")

        # Write test to a temp file
        test_file = _write_test_file(test, repo_path)
        if not test_file:
            continue

        try:
            # Step 1: Run on current version (HEAD)
            current_passed, current_output = _run_test(
                test_file, test.framework, repo_path, timeout
            )

            if current_passed:
                # Test passes on current version — not a catching test
                test.parent_passed = None
                test.current_failed = False
                test.current_output = current_output
                logger.debug(f"  {test.name}: passes on current (not catching)")
                continue

            test.current_failed = True
            test.current_output = current_output

            # Step 2: Checkout parent version and run
            parent_passed, parent_output = _run_on_parent(
                test_file, test, repo_path, timeout
            )

            test.parent_passed = parent_passed
            test.parent_output = parent_output

            if test.is_catching:
                logger.info(f"  CATCH: {test.name} — passes on parent, fails on current")
            else:
                logger.debug(f"  {test.name}: also fails on parent (not a regression)")

        except Exception as e:
            logger.error(f"Execution error for {test.name}: {e}")
            test.parent_passed = None
            test.current_failed = None

        finally:
            _cleanup_test_file(test_file)

    catching = [t for t in tests if t.is_catching]
    logger.info(
        f"Execution complete: {len(catching)}/{len(tests)} tests are catching"
    )
    return tests


def _write_test_file(test: CatchingTest, repo_path: str) -> str | None:
    """Write a test to a temporary file in the repo."""
    try:
        if test.framework == TestFramework.PYTEST:
            suffix = ".py"
            prefix = "test_jitcatch_"
        else:
            suffix = ".test.js"
            prefix = "jitcatch_"

        # Create temp file in repo's test directory or root
        test_dir = Path(repo_path)
        for candidate in ["tests", "test", "."]:
            d = test_dir / candidate
            if d.is_dir():
                test_dir = d
                break

        fd = tempfile.NamedTemporaryFile(
            mode="w",
            suffix=suffix,
            prefix=prefix,
            dir=str(test_dir),
            delete=False,
            encoding="utf-8",
        )
        fd.write(test.code)
        fd.close()
        return fd.name

    except Exception as e:
        logger.error(f"Failed to write test file: {e}")
        return None


def _run_test(
    test_file: str,
    framework: TestFramework,
    repo_path: str,
    timeout: int,
) -> tuple[bool, str]:
    """Run a test file and return (passed, output)."""
    if framework == TestFramework.PYTEST:
        cmd = ["python", "-m", "pytest", test_file, "-x", "-v", "--tb=short", "--no-header"]
    elif framework == TestFramework.JEST:
        cmd = ["npx", "jest", test_file, "--no-coverage", "--verbose"]
    elif framework == TestFramework.VITEST:
        cmd = ["npx", "vitest", "run", test_file, "--reporter=verbose"]
    else:
        cmd = ["python", "-m", "pytest", test_file, "-x", "-v"]

    try:
        result = subprocess.run(
            cmd,
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_get_env(repo_path),
        )
        output = (result.stdout + "\n" + result.stderr).strip()
        passed = result.returncode == 0
        return passed, output

    except subprocess.TimeoutExpired:
        return False, "Test timed out"
    except FileNotFoundError as e:
        return False, f"Test runner not found: {e}"
    except Exception as e:
        return False, f"Execution error: {e}"


def _run_on_parent(
    test_file: str,
    test: CatchingTest,
    repo_path: str,
    timeout: int,
) -> tuple[bool, str]:
    """Run the test against the parent version using git stash."""
    try:
        # Stash current changes
        subprocess.run(
            ["git", "stash", "--include-untracked"],
            cwd=repo_path,
            capture_output=True,
            timeout=30,
        )

        # Checkout parent
        subprocess.run(
            ["git", "checkout", "HEAD~1", "--", test.target_file],
            cwd=repo_path,
            capture_output=True,
            timeout=30,
        )

        # Run test on parent version
        passed, output = _run_test(test_file, test.framework, repo_path, timeout)

        return passed, output

    except Exception as e:
        logger.error(f"Failed to run on parent: {e}")
        return False, f"Parent execution error: {e}"

    finally:
        # Restore current version
        try:
            subprocess.run(
                ["git", "checkout", "HEAD", "--", test.target_file],
                cwd=repo_path,
                capture_output=True,
                timeout=30,
            )
            subprocess.run(
                ["git", "stash", "pop"],
                cwd=repo_path,
                capture_output=True,
                timeout=30,
            )
        except Exception:
            logger.warning("Failed to restore after parent test, attempting reset")
            subprocess.run(
                ["git", "checkout", "."],
                cwd=repo_path,
                capture_output=True,
                timeout=30,
            )


def _cleanup_test_file(test_file: str | None) -> None:
    """Remove temporary test file."""
    if test_file:
        try:
            Path(test_file).unlink(missing_ok=True)
        except Exception:
            pass


def _get_env(repo_path: str) -> dict[str, str]:
    """Get environment for test execution."""
    import os

    env = os.environ.copy()
    # Add repo to Python path
    src_path = str(Path(repo_path) / "src")
    if Path(src_path).exists():
        env["PYTHONPATH"] = src_path + os.pathsep + env.get("PYTHONPATH", "")
    else:
        env["PYTHONPATH"] = repo_path + os.pathsep + env.get("PYTHONPATH", "")
    return env
