# JiTCatch

**AI-powered catching tests that find bugs before code review.**

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![GitHub Actions](https://img.shields.io/badge/CI-GitHub_Actions-2088FF?logo=github-actions)](action.yml)
[![Tests](https://img.shields.io/badge/tests-291%20passed-brightgreen)]()
[![Coverage](https://img.shields.io/badge/coverage-86%25-green)]()

> **The first open-source implementation** of Meta's **JiTTests** (FSE 2026) — Just-in-Time Catching Test generation at scale.

[Korean / 한국어](README_KO.md)

---

## Why JiTCatch?

Every developer has experienced this: a PR gets approved, merged, and deployed — only to discover it broke something in production. Existing tests didn't catch it because **no one wrote a test for that specific scenario**.

JiTCatch solves this by **automatically generating tests designed to fail** when your code change introduces a bug. No manual test writing. No waiting for production failures.

**Meta's results** at Facebook, Instagram, WhatsApp, and Messenger scale:
- **4x** better bug detection vs traditional tests
- **20x** better than coincidental failure detection
- **70%** reduction in code reviewer workload
- **15%** mutant kill rate (vs 2.4% for coverage-focused approaches)

*Source: [arXiv:2601.22832](https://arxiv.org/abs/2601.22832), FSE 2026 Industry Track*

---

## What are Catching Tests?

Traditional tests **pass** on current code and catch **future** regressions. Catching tests flip this entirely:

| | Traditional Tests | Catching Tests (JiTCatch) |
|---|---|---|
| **Design goal** | Pass now, catch future bugs | **Fail now, reveal current bugs** |
| **When created** | Before/after code changes | **At PR time, automatically** |
| **Lifecycle** | Permanent (maintained forever) | **Ephemeral (deleted after review)** |
| **Oracle** | Developer-written expectations | **Parent version behavior** |
| **Focus** | Code coverage | **Bug-finding (mutation-guided)** |

```
Parent version (before PR):  test PASSES  -->  behavior was correct
Current version (after PR):  test FAILS   -->  change broke something!
```

A catching test **passes on the parent version** but **fails on the current change** — mathematically proving the change broke observable behavior.

---

## How It Works

```
                          PR Submitted
                              |
                              v
               [1] Parse Diff (Tree-sitter AST)
                    Extract changed functions
                              |
                              v
               [2] Generate Mutants (LLM)
                    Create realistic bug variants
                    of changed code
                              |
                              v
               [3] Generate Catching Tests (LLM)
                    Write tests targeting each mutation
                              |
                              v
               [4] Dual Execution
                    Run on PARENT version --> must PASS
                    Run on CURRENT version -> must FAIL
                              |
                              v
               [5] 3-Layer Assessment
                    Layer 1: RubFake (rule-based filtering)
                    Layer 2: TP-Prob (LLM probability scoring)
                    Layer 3: Semantic alignment check
                              |
                              v
               [6] Report Results
                    PR comment + JSON report + console output
```

### The 6-Step Pipeline Explained

**Step 1 — Parse Diff**: Extracts changed files and functions using Tree-sitter AST parsing. Automatically filters noise (lockfiles, images, tests, configs). Supports Python, JavaScript, and TypeScript.

**Step 2 — Generate Mutants**: The LLM creates realistic bug variants of your changed code. These simulate bugs a real developer might accidentally introduce: operator swaps, off-by-one errors, null check removals, condition flips, etc. (10 mutation types total)

**Step 3 — Generate Catching Tests**: The LLM writes tests specifically designed to catch each mutant. These tests verify the OLD behavior — if they fail on the NEW code, it means your change broke something.

**Step 4 — Dual Execution**: Each test runs twice — first on the parent version (must pass), then on the current version (if it fails, it's a catch candidate). This uses the "regression oracle" — the parent version's behavior as ground truth.

**Step 5 — 3-Layer Assessment**: Inspired by Meta's architecture, this pipeline filters false positives:
- **Layer 1 (RubFake)**: Rule-based anti-pattern detection — catches dangerous operations, trivial assertions, infrastructure errors, flaky patterns (19 pattern categories)
- **Layer 2 (TP-Prob)**: LLM rates the probability (0.0-1.0) that the failure reveals a genuine bug
- **Layer 3 (Semantic)**: LLM verifies the test logically aligns with the actual code change

**Step 6 — Report**: Results are posted as a PR comment with severity ratings, confidence scores, generated test code, and failure output.

---

## Quick Start

### Option 1: GitHub Action (Recommended for Teams)

```yaml
# .github/workflows/jitcatch.yml
name: JiTCatch
on:
  pull_request:
    types: [opened, synchronize]

jobs:
  catch-bugs:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0  # Required for parent version comparison

      - uses: wjddusrb03/jitcatch@v1
        with:
          llm_provider: claude          # or "openai"
          api_key: ${{ secrets.ANTHROPIC_API_KEY }}
          language: auto                # auto-detect from changed files
          test_framework: auto          # auto-detect (pytest/jest/vitest)
          max_mutants: 3                # mutants per changed function
          max_tests: 10                 # max catching tests to generate
          confidence_threshold: 0.7     # minimum confidence to report
          comment_on_pr: true           # post results as PR comment
          fail_on_catch: false          # set true to block merging on bugs
```

### Option 2: CLI Tool (For Individual Developers)

```bash
# Install with your preferred LLM provider
pip install jitcatch[claude]     # Claude (Anthropic)
pip install jitcatch[openai]     # OpenAI
pip install jitcatch[all]        # Both providers

# Set your API key
export ANTHROPIC_API_KEY=sk-ant-...
# or
export OPENAI_API_KEY=sk-...

# Quick check: scan uncommitted changes for bugs
jitcatch check .

# Full run: analyze a specific diff
git diff main...feature > changes.patch
jitcatch run --diff-file changes.patch --repo-path .

# With all options
jitcatch run \
  --diff-file changes.patch \
  --repo-path . \
  --provider claude \
  --language python \
  --test-framework pytest \
  --max-mutants 5 \
  --max-tests 15 \
  --confidence-threshold 0.8 \
  --output-json report.json

# View system info and dependency status
jitcatch info
```

### Option 3: Python Library (For Custom Integration)

```python
from jitcatch.core import run_on_diff_string, run_pipeline
from jitcatch.models import Config

# Simple usage
diff = open("changes.patch").read()
report = run_on_diff_string(
    diff_text=diff,
    repo_path="/path/to/repo",
    api_key="sk-ant-...",
    provider="claude",
    max_tests=10,
)

print(f"Found {report.bugs_found} potential bugs")
for catch in report.catches:
    print(f"  [{catch.severity.value.upper()}] {catch.target_function}")
    print(f"    File: {catch.target_file}")
    print(f"    Confidence: {catch.confidence:.0%}")
    print(f"    Description: {catch.description}")
    print()

# Advanced usage with full config
config = Config(
    llm_provider="openai",
    api_key="sk-...",
    model="gpt-4o",
    diff_file="changes.patch",
    repo_path=".",
    max_mutants=5,
    max_tests=20,
    confidence_threshold=0.8,
    output_json="report.json",
)
report = run_pipeline(config)
```

---

## Example Output

### GitHub PR Comment

> ## :dart: JiTCatch: 2 potential bug(s) found
>
> | Metric | Value |
> |---|---|
> | Tests generated | 8 |
> | Catching tests | 2 |
> | False positives filtered | 3 |
> | Duration | 45.2s |
>
> ### :orange_circle: Bug 1: `calculate` in `src/utils.py`
> **Severity**: HIGH
> **Confidence**: 92%
> **Description**: Off-by-one error — `calculate(0, 0)` returns 1 instead of 0 after the boundary condition change.
>
> <details>
> <summary>Generated catching test</summary>
>
> ```python
> def test_calculate_zero_boundary():
>     """Catches off-by-one: parent returns 0, current returns 1."""
>     assert calculate(0, 0) == 0
> ```
> </details>

### Console Output

```
╭──────── JiTCatch: 2 potential bug(s) found ────────╮
│  Tests generated          8                         │
│  Tests executed           8                         │
│  Catching tests           5                         │
│  True positives           2                         │
│  False positives filtered 3                         │
│  Duration                 45.2s                     │
│  LLM calls                12                        │
╰─────────────────────────────────────────────────────╯
╭──── Bug 1: test_calculate_zero_boundary ────╮
│  File          src/utils.py                  │
│  Function      calculate                     │
│  Severity      HIGH                          │
│  Confidence    92%                            │
│  Description   Off-by-one error              │
╰──────────────────────────────────────────────╯
```

---

## 3-Layer Assessment Pipeline

The key innovation that separates JiTCatch from simple test generators is the **3-layer false positive filtering**:

### Layer 1: RubFake (Rule-Based False-positive Killing)
Deterministic analysis of test code and execution output. Catches:
- **Dangerous operations**: `os.system`, `exec`, `eval`, `shutil.rmtree`, SQL injection
- **Flaky patterns**: `time.sleep`, `random`, non-deterministic values
- **Fragile tests**: private member access, excessive mocking, reflection
- **Trivial tests**: `assert True`, empty bodies
- **Infrastructure failures**: `ImportError`, `SyntaxError`, `ConnectionError`
- **Accumulation rule**: 3+ warnings = automatic rejection

### Layer 2: TP-Prob (True Positive Probability)
LLM-based binary classification. Rates the probability (0.0-1.0) that the test failure reveals a genuine bug vs a false positive. Uses the test code, failure output, and diff context.

### Layer 3: Semantic Alignment
LLM verifies the test logically aligns with the actual code change. Rejects tests that:
- Test unrelated behavior
- Assert on implementation details, not contracts
- Use arbitrary expected values

**Combined, these three layers reduce false positives by ~70%** (Meta's reported figure).

---

## Supported Languages & Frameworks

| Language | File Extensions | Test Frameworks | AST Parser |
|---|---|---|---|
| Python | `.py` | pytest | Tree-sitter |
| JavaScript | `.js`, `.jsx` | Jest, Vitest | Tree-sitter |
| TypeScript | `.ts`, `.tsx` | Jest, Vitest | Tree-sitter |

### Auto-Detection
- **Language**: Detected from file extensions in the diff
- **Framework**: Detected from language (Python -> pytest, JS/TS -> Jest)
- Both can be overridden with `--language` and `--test-framework`

---

## Configuration Reference

| Option | Default | Description |
|---|---|---|
| `llm_provider` | `claude` | LLM provider (`claude` or `openai`) |
| `model` | auto | Model name (defaults: claude-sonnet-4-20250514 / gpt-4o) |
| `language` | `auto` | Target language (`auto`, `python`, `javascript`, `typescript`) |
| `test_framework` | `auto` | Test framework (`auto`, `pytest`, `jest`, `vitest`) |
| `max_mutants` | `3` | Maximum mutants generated per changed function |
| `max_tests` | `10` | Maximum catching tests to generate total |
| `confidence_threshold` | `0.7` | Minimum confidence score to report (0.0-1.0) |
| `timeout` | `300` | Test execution timeout in seconds |
| `comment_on_pr` | `false` | Post results as a GitHub PR comment |
| `fail_on_catch` | `false` | Fail the GitHub Action if bugs are caught |

### Environment Variables
| Variable | Description |
|---|---|
| `JITCATCH_API_KEY` | API key (primary) |
| `ANTHROPIC_API_KEY` | Anthropic/Claude API key (fallback) |
| `OPENAI_API_KEY` | OpenAI API key (fallback) |
| `GITHUB_TOKEN` | GitHub token for PR comments (auto-set in Actions) |

---

## Mutation Types

JiTCatch generates 10 types of realistic mutations:

| Mutation Type | Example | Bug Simulated |
|---|---|---|
| `operator_swap` | `a + b` -> `a - b` | Wrong arithmetic |
| `null_check_removal` | Remove `if x is None` guard | NullPointerException |
| `boundary_change` | `x > 0` -> `x >= 0` | Off-by-one |
| `return_value_change` | `return result` -> `return None` | Wrong return |
| `condition_flip` | `if valid` -> `if not valid` | Inverted logic |
| `exception_removal` | Remove `try/except` block | Unhandled crash |
| `argument_swap` | `func(a, b)` -> `func(b, a)` | Parameter confusion |
| `off_by_one` | `range(n)` -> `range(n+1)` | Loop boundary |
| `type_change` | `int(x)` -> `str(x)` | Type mismatch |
| `default_value_change` | `def f(x=0)` -> `def f(x=1)` | Wrong default |

---

## How It Compares

| Feature | JiTCatch | Qodo Cover | Diffblue | Mutahunter |
|---|---|---|---|---|
| **Test philosophy** | Catching (designed to fail) | Hardening (designed to pass) | Hardening | Mutation only |
| **Trigger** | PR diff | Manual/CI | Manual/CI | PR diff |
| **Mutation-guided** | Yes | No | No | Yes |
| **3-layer assessment** | Yes | No | No | No |
| **Ephemeral tests** | Yes (never committed) | No | No | No |
| **Dual execution** | Yes (parent vs current) | No | No | Partial |
| **GitHub Action** | Yes | Yes | No | Yes |
| **Languages** | Python, JS, TS | 12+ | Java, Python | Language-agnostic |
| **LLM support** | Claude + OpenAI | Multiple | None (rule-based) | Multiple |
| **Open source** | MIT | Partial | Commercial | MIT |

---

## Background: Meta's JiTTests Paper

This project implements the core concepts from:

**"Just-in-Time Catching Test Generation at Meta"** (FSE 2026)
- Paper: [arXiv:2601.22832](https://arxiv.org/abs/2601.22832)
- Blog: [Meta Engineering — The Death of Traditional Testing](https://engineering.fb.com/2026/02/11/developer-tools/the-death-of-traditional-testing-agentic-development-jit-testing-revival/)

Key findings from Meta's deployment:
- Analyzed **22,126 tests** across Facebook, Instagram, WhatsApp, Messenger
- **4x** better bug detection vs traditional hardening tests
- **20x** better than coincidental failure detection
- **70%** reduction in human review workload
- **15%** mutant kill rate (vs 2.4% for coverage-focused approaches)
- **51%** of catching tests also improve code coverage

JiTCatch is not affiliated with Meta. This is an independent open-source implementation inspired by their published research.

---

## Development

```bash
# Clone and install in development mode
git clone https://github.com/wjddusrb03/jitcatch.git
cd jitcatch
pip install -e ".[dev,all]"

# Run tests (291 tests, 86% coverage)
pytest

# Run with coverage report
pytest --cov=jitcatch --cov-report=term-missing

# Run specific test module
pytest tests/test_assessor.py -v
```

### Project Structure

```
jitcatch/
├── action.yml                     # GitHub Action definition
├── pyproject.toml                 # Build config & dependencies
├── src/jitcatch/
│   ├── models.py                  # 12 core data models
│   ├── cli.py                     # Click CLI (run, check, info)
│   ├── core.py                    # Pipeline orchestrator
│   ├── llm_client.py              # Claude/OpenAI unified client
│   ├── reporter.py                # Console, JSON, GitHub PR reports
│   ├── parsers/
│   │   ├── diff_parser.py         # Git diff parsing + filtering
│   │   └── function_extractor.py  # Tree-sitter AST + regex fallback
│   ├── generators/
│   │   ├── mutant_gen.py          # LLM mutation generation
│   │   └── test_gen.py            # LLM catching test generation
│   ├── executors/
│   │   └── executor.py            # Test execution (parent vs current)
│   └── assessors/
│       └── assessor.py            # 3-layer false positive filtering
└── tests/                         # 291 tests across 10 test files
```

---

## Known Limitations

- **LLM cost**: Each PR analysis requires 4-8 LLM API calls. Estimated cost: ~$0.02-0.10 per PR with Claude Sonnet.
- **Language support**: Currently Python, JavaScript, TypeScript. More languages planned.
- **Git dependency**: Requires `git` installed and the repo to have at least 2 commits (for parent comparison).
- **Test runner**: Requires `pytest` (Python) or `npx jest/vitest` (JS/TS) installed in the CI environment.
- **False positive rate**: ~20% of reported catches may be false positives (vs ~80% without the 3-layer filter).

---

## Contributing & Feedback

This is the **first open-source implementation** of Meta's JiTTests concept. We'd love your feedback!

- **Found a bug?** Please [open an issue](https://github.com/wjddusrb03/jitcatch/issues) with your diff and error output.
- **False positive?** Share the generated test and actual code change — it helps us improve the assessor pipeline.
- **Feature request?** Open an issue describing your use case.
- **Want to contribute?** PRs welcome! See the Development section above.

If JiTCatch helped you catch a real bug, we'd love to hear about it!

---

## License

MIT License. See [LICENSE](LICENSE) for details.
