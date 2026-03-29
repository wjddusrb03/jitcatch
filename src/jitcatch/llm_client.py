"""LLM client abstraction for Claude and OpenAI."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from .models import Config

logger = logging.getLogger(__name__)


@dataclass
class LLMResponse:
    """Response from an LLM call."""

    content: str
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class LLMClient:
    """Unified LLM client supporting Claude and OpenAI."""

    config: Config
    _call_count: int = field(default=0, init=False)
    _total_tokens: int = field(default=0, init=False)

    def call(
        self,
        system: str,
        user: str,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> LLMResponse:
        """Make a synchronous LLM call."""
        self._call_count += 1

        if self.config.llm_provider == "claude":
            response = self._call_claude(system, user, temperature, max_tokens)
        elif self.config.llm_provider == "openai":
            response = self._call_openai(system, user, temperature, max_tokens)
        else:
            raise ValueError(f"Unknown provider: {self.config.llm_provider}")

        self._total_tokens += response.total_tokens
        return response

    def call_json(
        self,
        system: str,
        user: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> dict[str, Any]:
        """Make an LLM call and parse JSON from the response."""
        response = self.call(system, user, temperature, max_tokens)
        return self._extract_json(response.content)

    def call_yaml(
        self,
        system: str,
        user: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> dict[str, Any]:
        """Make an LLM call and parse YAML from the response."""
        import yaml

        response = self.call(system, user, temperature, max_tokens)
        content = response.content

        # Extract YAML from code blocks if present
        yaml_match = re.search(r"```ya?ml\s*\n(.*?)```", content, re.DOTALL)
        if yaml_match:
            content = yaml_match.group(1)

        try:
            return yaml.safe_load(content) or {}
        except yaml.YAMLError:
            # Retry with repair
            logger.warning("YAML parse failed, attempting repair")
            repair_resp = self.call(
                system="Fix the following YAML so it is valid. Return ONLY the corrected YAML, nothing else.",
                user=content,
                temperature=0.0,
                max_tokens=max_tokens,
            )
            return yaml.safe_load(repair_resp.content) or {}

    @property
    def stats(self) -> dict[str, int]:
        return {"calls": self._call_count, "tokens": self._total_tokens}

    def _call_claude(
        self, system: str, user: str, temperature: float, max_tokens: int
    ) -> LLMResponse:
        try:
            import anthropic
        except ImportError:
            raise ImportError(
                "anthropic package required. Install with: pip install jitcatch[claude]"
            )

        client = anthropic.Anthropic(api_key=self.config.api_key)
        response = client.messages.create(
            model=self.config.get_model(),
            max_tokens=max_tokens,
            temperature=temperature,
            system=system,
            messages=[{"role": "user", "content": user}],
        )

        return LLMResponse(
            content=response.content[0].text,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )

    def _call_openai(
        self, system: str, user: str, temperature: float, max_tokens: int
    ) -> LLMResponse:
        try:
            import openai
        except ImportError:
            raise ImportError(
                "openai package required. Install with: pip install jitcatch[openai]"
            )

        client = openai.OpenAI(api_key=self.config.api_key)
        response = client.chat.completions.create(
            model=self.config.get_model(),
            temperature=temperature,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )

        choice = response.choices[0]
        usage = response.usage

        return LLMResponse(
            content=choice.message.content or "",
            model=response.model,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
        )

    @staticmethod
    def _extract_json(text: str) -> dict[str, Any]:
        """Extract JSON from LLM response, handling code blocks."""
        # Try to find JSON in code blocks
        json_match = re.search(r"```(?:json)?\s*\n(.*?)```", text, re.DOTALL)
        if json_match:
            text = json_match.group(1)

        # Try direct parse
        text = text.strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Try to find the first { ... } or [ ... ]
        for start_char, end_char in [("{", "}"), ("[", "]")]:
            start = text.find(start_char)
            if start == -1:
                continue
            depth = 0
            for i in range(start, len(text)):
                if text[i] == start_char:
                    depth += 1
                elif text[i] == end_char:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(text[start : i + 1])
                        except json.JSONDecodeError:
                            break

        logger.warning("Failed to extract JSON from response")
        return {}
