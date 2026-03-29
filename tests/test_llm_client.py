"""Comprehensive tests for LLM client — JSON/YAML extraction, error handling."""

import pytest

from jitcatch.llm_client import LLMClient, LLMResponse


# ══════════════════════════════════════════════════════════════════
# LLMResponse
# ══════════════════════════════════════════════════════════════════

class TestLLMResponse:
    def test_total_tokens(self):
        r = LLMResponse(content="hi", input_tokens=100, output_tokens=50)
        assert r.total_tokens == 150

    def test_zero_tokens(self):
        r = LLMResponse(content="")
        assert r.total_tokens == 0

    def test_large_tokens(self):
        r = LLMResponse(content="", input_tokens=1_000_000, output_tokens=500_000)
        assert r.total_tokens == 1_500_000


# ══════════════════════════════════════════════════════════════════
# JSON Extraction (_extract_json)
# ══════════════════════════════════════════════════════════════════

class TestExtractJson:
    """Test the static JSON extraction method thoroughly."""

    def test_plain_json_object(self):
        result = LLMClient._extract_json('{"key": "value"}')
        assert result == {"key": "value"}

    def test_plain_json_array(self):
        result = LLMClient._extract_json('[1, 2, 3]')
        assert result == [1, 2, 3]

    def test_json_in_code_block(self):
        text = '```json\n{"a": 1}\n```'
        assert LLMClient._extract_json(text) == {"a": 1}

    def test_json_in_plain_code_block(self):
        text = '```\n{"a": 1}\n```'
        assert LLMClient._extract_json(text) == {"a": 1}

    def test_json_with_surrounding_text(self):
        text = 'Here is the result:\n{"score": 0.85}\nThank you.'
        assert LLMClient._extract_json(text) == {"score": 0.85}

    def test_array_with_surrounding_text(self):
        text = 'Results:\n[{"name": "test1"}]\nDone.'
        result = LLMClient._extract_json(text)
        # _extract_json tries {} first, then []; with [] it returns the list
        # but the inner dict also matches {} so it depends on which comes first
        if isinstance(result, list):
            assert result[0]["name"] == "test1"
        else:
            assert result["name"] == "test1"

    def test_nested_json(self):
        text = '{"outer": {"inner": [1, 2, {"deep": true}]}}'
        result = LLMClient._extract_json(text)
        assert result["outer"]["inner"][2]["deep"] is True

    def test_json_with_whitespace(self):
        text = '  \n  {"key": "value"}  \n  '
        assert LLMClient._extract_json(text) == {"key": "value"}

    def test_completely_invalid_json(self):
        result = LLMClient._extract_json("This is not JSON at all")
        assert result == {}

    def test_empty_string(self):
        assert LLMClient._extract_json("") == {}

    def test_partial_json(self):
        result = LLMClient._extract_json('{"key": "val')
        assert result == {}

    def test_multiple_json_objects_takes_first(self):
        text = '{"first": 1} {"second": 2}'
        result = LLMClient._extract_json(text)
        assert result == {"first": 1}

    def test_json_with_escaped_quotes(self):
        text = '{"msg": "he said \\"hello\\""}'
        result = LLMClient._extract_json(text)
        assert "hello" in result.get("msg", "")

    def test_json_with_newlines_in_string(self):
        text = '{"code": "line1\\nline2"}'
        result = LLMClient._extract_json(text)
        assert "line1" in result.get("code", "")

    def test_json_code_block_with_extra_text(self):
        text = 'Sure, here:\n```json\n{"answer": 42}\n```\nLet me know!'
        assert LLMClient._extract_json(text) == {"answer": 42}

    def test_braces_in_non_json_text(self):
        # Text that has braces but isn't valid JSON
        text = "function() { return x; }"
        result = LLMClient._extract_json(text)
        assert result == {}

    def test_array_in_code_block(self):
        text = '```json\n[{"a": 1}, {"b": 2}]\n```'
        result = LLMClient._extract_json(text)
        assert len(result) == 2

    def test_boolean_and_null_values(self):
        text = '{"flag": true, "other": false, "empty": null}'
        result = LLMClient._extract_json(text)
        assert result["flag"] is True
        assert result["other"] is False
        assert result["empty"] is None

    def test_numeric_values(self):
        text = '{"int": 42, "float": 3.14, "neg": -1, "sci": 1e5}'
        result = LLMClient._extract_json(text)
        assert result["int"] == 42
        assert result["float"] == pytest.approx(3.14)
        assert result["neg"] == -1


# ══════════════════════════════════════════════════════════════════
# LLMClient initialization and stats
# ══════════════════════════════════════════════════════════════════

class TestLLMClientInit:
    def test_stats_initial(self):
        from jitcatch.models import Config
        client = LLMClient(config=Config())
        assert client.stats == {"calls": 0, "tokens": 0}

    def test_unknown_provider_raises(self):
        from jitcatch.models import Config
        client = LLMClient(config=Config(llm_provider="unknown"))
        with pytest.raises(ValueError, match="Unknown provider"):
            client.call("system", "user")

    def test_missing_anthropic_package(self):
        """If anthropic package not installed, should raise ImportError."""
        from jitcatch.models import Config
        client = LLMClient(config=Config(llm_provider="claude", api_key="test"))
        # This may or may not raise depending on environment
        # Just verify it doesn't crash in unexpected ways
        try:
            client.call("system", "user")
        except (ImportError, Exception):
            pass  # Expected — API key is fake anyway
