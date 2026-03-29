"""LLM-based catching test generation — creates tests designed to FAIL on code changes."""

from __future__ import annotations

import hashlib
import logging

from ..llm_client import LLMClient
from ..models import (
    CatchingTest,
    FunctionChange,
    Language,
    Mutant,
    Severity,
    TestFramework,
)

logger = logging.getLogger(__name__)

TEST_SYSTEM_PROMPT = """You are an expert test engineer specializing in CATCHING TESTS.

A catching test is fundamentally different from a normal test:
- Normal test: Passes on current code, catches future regressions
- **Catching test: PASSES on the old version but FAILS on the new version, revealing a potential bug**

Your job is to write catching tests that expose potential bugs introduced by a code change.

METHODOLOGY (from Meta's JiTTests, FSE 2026):
1. Analyze what changed between old and new versions
2. Identify what behavior the old version guarantees that the new version might break
3. Write tests that verify the OLD behavior — if they fail on the NEW code, it means the change broke something

TEST QUALITY RULES:
- Each test must be self-contained and runnable
- Include all necessary imports
- Use descriptive test names explaining what behavior is being verified
- Test ONE specific behavior per test function
- Add a brief docstring explaining the catching intent
- Do NOT use mocks unless absolutely necessary
- Do NOT test private/internal implementation details
- Focus on observable behavior and return values

SEVERITY CLASSIFICATION:
- critical: Data loss, security vulnerability, crash
- high: Incorrect return values, broken API contracts
- medium: Edge case failures, unexpected behavior
- low: Minor behavioral changes, style issues

Return a JSON array:
[
  {
    "name": "test_function_name",
    "code": "complete test code including imports",
    "description": "What bug this test catches",
    "severity": "critical|high|medium|low"
  }
]

Return ONLY the JSON array, no other text."""

TEST_USER_TEMPLATE = """Generate {max_tests} catching tests for this code change.

**File**: {file_path}
**Function**: `{func_name}`
**Language**: {language}
**Test Framework**: {framework}

**Old version (the "correct" behavior)**:
```{lang_ext}
{old_source}
```

**New version (what we're testing)**:
```{lang_ext}
{new_source}
```

**Imports/Context**:
```{lang_ext}
{imports}
```

**Mutants generated for this function** (realistic bugs that could lurk in the change):
{mutants_section}

Write catching tests that:
1. Would PASS on the old version
2. Would FAIL on the new version IF the change introduced a bug
3. Target the specific lines/logic that changed
4. Cover the mutant scenarios listed above

{framework_hint}"""

FRAMEWORK_HINTS = {
    TestFramework.PYTEST: """Use pytest style:
- Function names starting with `test_`
- Use plain `assert` statements
- Import the module under test at the top
- Use `pytest.raises` for exception testing""",
    TestFramework.JEST: """Use Jest style:
- Use `describe` and `it`/`test` blocks
- Use `expect().toBe()`, `expect().toEqual()`, etc.
- Import the module under test at the top
- Use `expect(() => ...).toThrow()` for exceptions""",
    TestFramework.VITEST: """Use Vitest style (similar to Jest):
- Use `describe` and `it`/`test` blocks
- Import from 'vitest': { describe, it, expect }
- Use `expect().toBe()`, `expect().toEqual()`, etc.""",
}


def generate_catching_tests(
    functions: list[FunctionChange],
    mutants: list[Mutant],
    llm: LLMClient,
    framework: TestFramework | None = None,
    max_tests: int = 10,
) -> list[CatchingTest]:
    """Generate catching tests for changed functions."""
    all_tests: list[CatchingTest] = []

    # Group mutants by function
    mutants_by_func: dict[str, list[Mutant]] = {}
    for m in mutants:
        key = f"{m.function.file_path}::{m.function.name}"
        mutants_by_func.setdefault(key, []).append(m)

    tests_per_func = max(1, max_tests // max(1, len(functions)))

    for func in functions:
        if not func.new_source.strip():
            continue

        fw = framework or TestFramework.default_for(func.language)
        func_key = f"{func.file_path}::{func.name}"
        func_mutants = mutants_by_func.get(func_key, [])

        logger.info(
            f"Generating catching tests for {func.name} "
            f"({len(func_mutants)} mutants, framework={fw.value})"
        )

        mutants_section = _format_mutants(func_mutants)
        lang_ext = func.language.value

        user_prompt = TEST_USER_TEMPLATE.format(
            max_tests=tests_per_func,
            file_path=func.file_path,
            func_name=func.name,
            language=func.language.value,
            framework=fw.value,
            lang_ext=lang_ext,
            old_source=func.old_source or "(new function — no old version)",
            new_source=func.new_source,
            imports=func.imports or "(none)",
            mutants_section=mutants_section,
            framework_hint=FRAMEWORK_HINTS.get(fw, ""),
        )

        try:
            response = llm.call_json(
                system=TEST_SYSTEM_PROMPT,
                user=user_prompt,
                temperature=0.3,
                max_tokens=8192,
            )
        except Exception as e:
            logger.error(f"LLM call failed for test gen of {func.name}: {e}")
            continue

        tests_data = response if isinstance(response, list) else response.get("tests", [])

        for i, t_data in enumerate(tests_data[:tests_per_func]):
            try:
                test_id = hashlib.sha256(
                    f"{func.name}:{i}:{t_data.get('name', '')}".encode()
                ).hexdigest()[:12]

                severity_str = t_data.get("severity", "medium")
                try:
                    severity = Severity(severity_str)
                except ValueError:
                    severity = Severity.MEDIUM

                # Find associated mutant if any
                associated_mutant = func_mutants[i] if i < len(func_mutants) else None

                test = CatchingTest(
                    id=test_id,
                    name=t_data.get("name", f"test_catch_{func.name}_{i}"),
                    code=t_data.get("code", ""),
                    target_function=func.name,
                    target_file=func.file_path,
                    mutant=associated_mutant,
                    description=t_data.get("description", ""),
                    severity=severity,
                    framework=fw,
                )

                if test.code.strip():
                    all_tests.append(test)
                    logger.debug(f"  Generated test: {test.name}")

            except Exception as e:
                logger.warning(f"Failed to parse test {i} for {func.name}: {e}")

    logger.info(f"Generated {len(all_tests)} catching tests")
    return all_tests


def _format_mutants(mutants: list[Mutant]) -> str:
    """Format mutants for inclusion in the prompt."""
    if not mutants:
        return "(No mutants generated — focus on the diff itself)"

    parts = []
    for i, m in enumerate(mutants, 1):
        parts.append(
            f"Mutant {i} ({m.mutant_type.value}): {m.description}\n"
            f"```\n{m.mutated_code[:500]}\n```"
        )
    return "\n\n".join(parts)
