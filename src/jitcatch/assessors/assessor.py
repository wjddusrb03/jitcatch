"""3-layer assessor pipeline — filters false positives from catching tests.

Inspired by Meta's JiTTests assessor architecture:
  Layer 1: RubFake — Rule-based anti-pattern detection
  Layer 2: TP Prob — LLM probability scoring
  Layer 3: Semantic — LLM semantic alignment check
"""

from __future__ import annotations

import logging
import re

from ..llm_client import LLMClient
from ..models import AssessmentResult, CatchingTest, Severity

logger = logging.getLogger(__name__)

# ── Layer 1: Rule-Based Anti-Patterns (RubFake) ──────────────────────

ANTI_PATTERNS = [
    # Test infrastructure issues
    (r"import\s+mock|from\s+unittest\.mock\s+import|jest\.mock\(",
     "Excessive mocking may cause false failures"),
    (r"time\.sleep|setTimeout|asyncio\.sleep",
     "Sleep-based timing may cause flaky results"),
    (r"random\.|Math\.random|uuid\.",
     "Non-deterministic values may cause flaky results"),
    # Accessing internals
    (r"\._\w+\(|\.#\w+",
     "Accessing private/protected members"),
    (r"__dict__|getattr.*private|Reflect\.",
     "Reflection-based access is fragile"),
    # File system / network
    (r"open\(|fs\.read|fs\.write|fetch\(|requests\.|httpx\.",
     "I/O operations may cause flaky results"),
    # Empty or trivial tests
    (r"assert\s+True|expect\(true\)|assert\s+1\s*==\s*1",
     "Trivially passing assertion"),
    (r"pass\s*$|return\s*$",
     "Empty test body"),
]

CRITICAL_ANTI_PATTERNS = [
    (r"os\.system|subprocess\.call|exec\(|eval\(",
     "DANGEROUS: Test executes arbitrary code"),
    (r"rm\s+-rf|rmdir|shutil\.rmtree",
     "DANGEROUS: Test deletes files"),
    (r"DROP\s+TABLE|DELETE\s+FROM|TRUNCATE",
     "DANGEROUS: Test modifies database"),
]


def assess_tests(
    tests: list[CatchingTest],
    llm: LLMClient,
    confidence_threshold: float = 0.7,
) -> list[CatchingTest]:
    """Run the 3-layer assessor pipeline on catching test candidates.

    Only tests that are already catching (parent_passed=True, current_failed=True)
    are assessed. Others are skipped.
    """
    candidates = [t for t in tests if t.is_catching]

    if not candidates:
        logger.info("No catching test candidates to assess")
        return tests

    logger.info(f"Assessing {len(candidates)} catching test candidates")

    for test in candidates:
        result = AssessmentResult(test_id=test.id)

        # Layer 1: Rule-based (RubFake)
        result = _layer1_rubfake(test, result)

        if not result.rule_based_pass:
            test.confidence = 0.0
            test.is_true_positive = False
            test.assessment_reason = "; ".join(result.rule_based_reasons)
            logger.debug(f"  {test.name}: REJECTED by RubFake")
            continue

        # Layer 2: LLM probability scoring
        result = _layer2_tp_prob(test, llm, result)

        # Layer 3: Semantic alignment
        result = _layer3_semantic(test, llm, result)

        # Final decision
        test.confidence = result.final_confidence
        test.is_true_positive = result.is_true_positive
        test.assessment_reason = _build_reason(result)

        if test.is_true_positive and test.confidence >= confidence_threshold:
            logger.info(
                f"  {test.name}: TRUE POSITIVE (confidence={test.confidence:.2f})"
            )
        else:
            logger.debug(
                f"  {test.name}: filtered (confidence={test.confidence:.2f})"
            )

    # Update severity based on confidence
    for test in candidates:
        if test.is_true_positive and test.confidence >= confidence_threshold:
            if test.confidence >= 0.9:
                test.severity = Severity.HIGH
            elif test.confidence >= 0.75:
                test.severity = Severity.MEDIUM
            # Keep original severity if it was already critical/high

    accepted = [
        t for t in candidates
        if t.is_true_positive and t.confidence >= confidence_threshold
    ]
    logger.info(f"Assessment complete: {len(accepted)}/{len(candidates)} accepted")

    return tests


def _layer1_rubfake(
    test: CatchingTest, result: AssessmentResult
) -> AssessmentResult:
    """Layer 1: Rule-Based False-positive Killing Environment.

    Scans test code and output for anti-patterns that indicate false positives.
    """
    code = test.code
    output = test.current_output

    # Check critical anti-patterns (instant rejection)
    for pattern, reason in CRITICAL_ANTI_PATTERNS:
        if re.search(pattern, code, re.IGNORECASE):
            result.rule_based_pass = False
            result.rule_based_reasons.append(f"CRITICAL: {reason}")
            return result

    # Check standard anti-patterns (accumulate warnings)
    warnings = 0
    for pattern, reason in ANTI_PATTERNS:
        if re.search(pattern, code, re.IGNORECASE):
            result.rule_based_reasons.append(reason)
            warnings += 1

    # Check output for signs of infrastructure failure
    if output:
        infra_patterns = [
            (r"ModuleNotFoundError|ImportError", "Missing module in test"),
            (r"SyntaxError", "Syntax error in generated test"),
            (r"IndentationError", "Indentation error in generated test"),
            (r"ConnectionError|TimeoutError|ConnectionRefused", "Network/timeout issue"),
            (r"PermissionError|FileNotFoundError", "File system issue"),
        ]
        for pattern, reason in infra_patterns:
            if re.search(pattern, output):
                result.rule_based_pass = False
                result.rule_based_reasons.append(f"Infrastructure: {reason}")
                return result

    # Too many warnings → likely false positive
    if warnings >= 3:
        result.rule_based_pass = False
        result.rule_based_reasons.append(
            f"Too many anti-patterns detected ({warnings})"
        )

    return result


def _layer2_tp_prob(
    test: CatchingTest, llm: LLMClient, result: AssessmentResult
) -> AssessmentResult:
    """Layer 2: True Positive Probability scoring via LLM.

    Asks the LLM to rate the probability that this test failure
    reveals a genuine bug vs being a false positive.
    """
    system = """You are a test assessment expert. Given a catching test that passes on the old version
but fails on the new version, rate the probability (0.0 to 1.0) that the failure reveals a GENUINE BUG
vs being a FALSE POSITIVE.

Consider:
- Does the test target meaningful behavior?
- Is the failure related to the actual code change?
- Could the failure be caused by test infrastructure issues?
- Is the assertion checking observable behavior (not implementation details)?

Return ONLY a JSON object: {"score": 0.XX, "reasoning": "brief explanation"}"""

    user = f"""**Test name**: {test.name}
**Target function**: {test.target_function}
**Target file**: {test.target_file}
**Test description**: {test.description}

**Test code**:
```
{test.code}
```

**Failure output on current version**:
```
{test.current_output[:1500]}
```

**Success output on parent version**:
```
{test.parent_output[:500]}
```

Rate the true positive probability (0.0 to 1.0)."""

    try:
        response = llm.call_json(system=system, user=user, temperature=0.1)
        result.probability_score = float(response.get("score", 0.5))
    except Exception as e:
        logger.warning(f"Layer 2 failed for {test.name}: {e}")
        result.probability_score = 0.5

    return result


def _layer3_semantic(
    test: CatchingTest, llm: LLMClient, result: AssessmentResult
) -> AssessmentResult:
    """Layer 3: Semantic alignment check via LLM.

    Verifies that the test logically aligns with the code change.
    """
    # Skip if probability is already very low
    if result.probability_score < 0.3:
        result.semantic_pass = False
        result.semantic_reason = "Skipped (low probability score)"
        return result

    system = """You are a code reviewer. Check if a catching test is SEMANTICALLY ALIGNED with a code change.

A test is semantically aligned if:
1. It tests behavior directly affected by the code change
2. The assertion makes logical sense for the function's purpose
3. The expected values are reasonable

A test is NOT aligned if:
1. It tests unrelated behavior
2. The assertion is about implementation details that aren't part of the contract
3. The expected values seem arbitrary

Answer with ONLY a JSON object: {"aligned": true/false, "reason": "brief explanation"}"""

    user = f"""**Code change description**: Function `{test.target_function}` in `{test.target_file}`
**Test description**: {test.description}

**Test code**:
```
{test.code}
```

Is this test semantically aligned with testing the code change?"""

    try:
        response = llm.call_json(system=system, user=user, temperature=0.1)
        result.semantic_pass = bool(response.get("aligned", True))
        result.semantic_reason = response.get("reason", "")
    except Exception as e:
        logger.warning(f"Layer 3 failed for {test.name}: {e}")
        result.semantic_pass = True  # Default to pass on error

    return result


def _build_reason(result: AssessmentResult) -> str:
    """Build a human-readable assessment reason."""
    parts = []
    if result.rule_based_reasons:
        parts.append(f"Rules: {'; '.join(result.rule_based_reasons)}")
    parts.append(f"TP probability: {result.probability_score:.2f}")
    if result.semantic_reason:
        parts.append(
            f"Semantic: {'aligned' if result.semantic_pass else 'misaligned'} — {result.semantic_reason}"
        )
    return " | ".join(parts)
