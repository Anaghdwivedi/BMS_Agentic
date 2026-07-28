"""
Tests for workflow utilities and LLM service helpers.

Focuses on pure-Python logic (no LLM calls, no DB writes):
  - LLMService._extract_json — JSON extraction from raw LLM output
  - LLMService.generate_json retry counter with mock
  - get_cache_stats() — stats dict shape
"""
import pytest
from unittest.mock import patch, MagicMock


# ── LLMService._extract_json ──────────────────────────────────────────────────

@pytest.fixture(scope="module")
def llm():
    with patch("app.services.llm_service.LLMService._init_clients"):
        from app.services.llm_service import LLMService
        return LLMService.__new__(LLMService)


def test_extract_json_clean_object(llm):
    raw = '{"title": "Test", "score": 90}'
    result = llm._extract_json(raw)
    import json
    assert json.loads(result) == {"title": "Test", "score": 90}


def test_extract_json_strips_markdown_fence(llm):
    raw = "```json\n{\"key\": \"value\"}\n```"
    result = llm._extract_json(raw)
    import json
    assert json.loads(result) == {"key": "value"}


def test_extract_json_strips_json_uppercase_fence(llm):
    raw = "```JSON\n{\"a\": 1}\n```"
    result = llm._extract_json(raw)
    import json
    assert json.loads(result) == {"a": 1}


def test_extract_json_prose_before_and_after(llm):
    raw = "Here is the JSON you requested:\n{\"x\": 42}\nHope this helps!"
    result = llm._extract_json(raw)
    import json
    assert json.loads(result) == {"x": 42}


def test_extract_json_nested_object(llm):
    raw = '{"outer": {"inner": [1, 2, 3]}}'
    result = llm._extract_json(raw)
    import json
    parsed = json.loads(result)
    assert parsed["outer"]["inner"] == [1, 2, 3]


def test_extract_json_array(llm):
    raw = '[{"id": 1}, {"id": 2}]'
    result = llm._extract_json(raw)
    import json
    assert json.loads(result) == [{"id": 1}, {"id": 2}]


# ── get_cache_stats ────────────────────────────────────────────────────────────

def test_get_cache_stats_returns_expected_keys():
    from app.services.llm_service import get_cache_stats
    stats = get_cache_stats()
    assert "size" in stats
    assert "hits" in stats
    assert "misses" in stats
    assert "hit_rate" in stats


def test_get_cache_stats_hit_rate_is_float():
    from app.services.llm_service import get_cache_stats
    stats = get_cache_stats()
    assert isinstance(stats["hit_rate"], float)
    assert 0.0 <= stats["hit_rate"] <= 1.0


def test_get_cache_stats_size_is_non_negative():
    from app.services.llm_service import get_cache_stats
    assert get_cache_stats()["size"] >= 0


# ── validate_config — unit check ───────────────────────────────────────────────

def test_validate_config_exits_on_missing_key(monkeypatch):
    """validate_config() calls sys.exit when required API key is absent."""
    import sys
    from app.core import config as cfg_module

    # Patch the cached settings to simulate missing key
    original = cfg_module.settings
    fake = MagicMock()
    fake.LLM_PROVIDER = "claude"
    fake.ANTHROPIC_API_KEY = ""
    fake.GROQ_API_KEY = ""
    fake.OPENAI_API_KEY = ""
    monkeypatch.setattr(cfg_module, "settings", fake)

    with pytest.raises(SystemExit):
        cfg_module.validate_config()

    monkeypatch.setattr(cfg_module, "settings", original)
