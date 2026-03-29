"""LLM-based mutant generation — creates realistic bug variants of changed code."""

from __future__ import annotations

import hashlib
import logging

from ..llm_client import LLMClient
from ..models import FunctionChange, Mutant, MutantType

logger = logging.getLogger(__name__)

MUTANT_SYSTEM_PROMPT = """You are a mutation testing expert. Your job is to create REALISTIC bug variants (mutants) of changed code.

These mutants should simulate bugs that a real developer might accidentally introduce. Focus on:
1. Operator swaps (==, !=, <, >, <=, >=, and, or)
2. Null/None check removals
3. Boundary condition changes (off-by-one errors)
4. Return value changes (wrong value, missing return)
5. Condition flips (negating boolean conditions)
6. Exception handling removal
7. Argument order swaps
8. Type conversion errors
9. Default value changes

IMPORTANT RULES:
- Each mutant should be a SMALL, REALISTIC change (1-3 lines different)
- The mutant must still be syntactically valid code
- Focus on the CHANGED lines, not existing code
- Mutants should represent bugs that existing tests might NOT catch

Return a JSON array of mutants with this structure:
[
  {
    "mutant_type": "operator_swap|null_check_removal|boundary_change|return_value_change|condition_flip|exception_removal|argument_swap|off_by_one|type_change|default_value_change",
    "description": "Brief description of the mutation",
    "mutated_code": "The full function with the mutation applied",
    "target_line": <line number of the mutation, or null>
  }
]

Return ONLY the JSON array, no other text."""

MUTANT_USER_TEMPLATE = """Generate {max_mutants} realistic mutants for this changed function.

**File**: {file_path}
**Function**: {func_name}
**Language**: {language}

**Old version (before change)**:
```{lang_ext}
{old_source}
```

**New version (after change)**:
```{lang_ext}
{new_source}
```

**Imports/Context**:
```{lang_ext}
{imports}
```

Focus on creating mutants that target the CHANGED parts of the code. Each mutant should represent a realistic bug that could slip through code review."""


def generate_mutants(
    functions: list[FunctionChange],
    llm: LLMClient,
    max_mutants_per_function: int = 3,
) -> list[Mutant]:
    """Generate mutants for each changed function using LLM."""
    all_mutants: list[Mutant] = []

    for func in functions:
        if not func.new_source.strip():
            continue

        logger.info(f"Generating mutants for {func.name} in {func.file_path}")

        lang_ext = _lang_extension(func.language.value)

        user_prompt = MUTANT_USER_TEMPLATE.format(
            max_mutants=max_mutants_per_function,
            file_path=func.file_path,
            func_name=func.name,
            language=func.language.value,
            lang_ext=lang_ext,
            old_source=func.old_source or "(new function — no old version)",
            new_source=func.new_source,
            imports=func.imports or "(none)",
        )

        try:
            response = llm.call_json(
                system=MUTANT_SYSTEM_PROMPT,
                user=user_prompt,
                temperature=0.4,
                max_tokens=4096,
            )
        except Exception as e:
            logger.error(f"LLM call failed for {func.name}: {e}")
            continue

        mutants_data = response if isinstance(response, list) else response.get("mutants", [])

        for i, m_data in enumerate(mutants_data[:max_mutants_per_function]):
            try:
                mutant_type_str = m_data.get("mutant_type", "operator_swap")
                try:
                    mutant_type = MutantType(mutant_type_str)
                except ValueError:
                    mutant_type = MutantType.OPERATOR_SWAP

                mutant_id = hashlib.sha256(
                    f"{func.name}:{i}:{m_data.get('mutated_code', '')}".encode()
                ).hexdigest()[:12]

                mutant = Mutant(
                    id=mutant_id,
                    function=func,
                    mutant_type=mutant_type,
                    description=m_data.get("description", "Unknown mutation"),
                    mutated_code=m_data.get("mutated_code", ""),
                    original_code=func.new_source,
                    target_line=m_data.get("target_line"),
                )

                if mutant.mutated_code.strip():
                    all_mutants.append(mutant)
                    logger.debug(f"  Generated mutant: {mutant.label}")

            except Exception as e:
                logger.warning(f"Failed to parse mutant {i} for {func.name}: {e}")

    logger.info(f"Generated {len(all_mutants)} total mutants")
    return all_mutants


def _lang_extension(language: str) -> str:
    """Get file extension hint for code blocks."""
    return {
        "python": "python",
        "javascript": "javascript",
        "typescript": "typescript",
    }.get(language, language)
