"""
Unit tests for DocumentAgent (Phase 1).

All tests mock LLMService and VectorStore so no real API calls are made.
"""
import pytest
from unittest.mock import MagicMock, patch

from app.core.constants import STATUS_COMPLETED, STATUS_FAILED


@pytest.fixture
def agent():
    with patch("app.agents.document_agent.LLMService"), \
         patch("app.agents.document_agent.VectorStore"):
        from app.agents.document_agent import DocumentAgent
        a = DocumentAgent()
    return a


# ── _chunk_text ────────────────────────────────────────────────────────────────

def test_chunk_text_single_chunk_when_short(agent):
    agent.chunk_size, agent.chunk_overlap = 200, 20
    text = "A" * 100
    chunks = agent._chunk_text(text)
    assert chunks == [text]


def test_chunk_text_multiple_chunks(agent):
    agent.chunk_size, agent.chunk_overlap = 100, 20
    text = "X" * 250
    chunks = agent._chunk_text(text)
    # [0:100], [80:180], [160:250]
    assert len(chunks) == 3
    assert len(chunks[0]) == 100
    assert len(chunks[1]) == 100
    assert len(chunks[2]) == 90


def test_chunk_text_overlap_content(agent):
    agent.chunk_size, agent.chunk_overlap = 10, 3
    text = "0123456789ABCDEF"  # 16 chars
    chunks = agent._chunk_text(text)
    assert chunks[0] == "0123456789"
    assert chunks[1].startswith("789")


def test_chunk_text_empty_returns_empty_list(agent):
    assert agent._chunk_text("") == []


def test_chunk_text_exact_boundary(agent):
    agent.chunk_size, agent.chunk_overlap = 50, 10
    text = "Y" * 50
    chunks = agent._chunk_text(text)
    assert len(chunks) == 1
    assert chunks[0] == text


# ── _clean_text ────────────────────────────────────────────────────────────────

def test_clean_text_removes_null_bytes(agent):
    dirty = "hello\x00world\x00end"
    result = agent._clean_text(dirty)
    assert "\x00" not in result
    assert "hello" in result


def test_clean_text_collapses_multiple_spaces(agent):
    dirty = "hello    world   foo"
    result = agent._clean_text(dirty)
    assert "  " not in result
    assert "hello world foo" in result


def test_clean_text_limits_blank_lines(agent):
    dirty = "line1\n\n\n\n\nline2"
    result = agent._clean_text(dirty)
    assert "\n\n\n" not in result
    assert "line1" in result
    assert "line2" in result


def test_clean_text_preserves_content(agent):
    original = "Supply and install solar panels at government building."
    result = agent._clean_text(original)
    assert "solar panels" in result


# ── _merge_results ─────────────────────────────────────────────────────────────

def _make_result(**overrides):
    base = {
        "title":                  "",
        "scope_of_work":          "",
        "eligibility_criteria":   [],
        "technical_requirements": [],
        "timeline":               "",
        "budget":                 "",
        "special_conditions":     [],
    }
    base.update(overrides)
    return base


def test_merge_string_takes_first_nonempty(agent):
    results = [
        _make_result(scope_of_work="First scope"),
        _make_result(scope_of_work="Second scope"),
    ]
    merged = agent._merge_results(results)
    assert merged["scope_of_work"] == "First scope"


def test_merge_string_skips_empty_first(agent):
    results = [
        _make_result(title=""),
        _make_result(title="Real Title"),
    ]
    merged = agent._merge_results(results)
    assert merged["title"] == "Real Title"


def test_merge_list_concatenates_and_deduplicates(agent):
    results = [
        _make_result(eligibility_criteria=["Criterion A", "Criterion B"]),
        _make_result(eligibility_criteria=["criterion a", "Criterion C"]),
    ]
    merged = agent._merge_results(results)
    lower_items = [i.lower() for i in merged["eligibility_criteria"]]
    assert lower_items.count("criterion a") == 1
    assert len(merged["eligibility_criteria"]) == 3


def test_merge_empty_input_returns_empty_dict(agent):
    merged = agent._merge_results([])
    assert merged["title"] == ""
    assert merged["eligibility_criteria"] == []


def test_merge_skips_non_dict_entries(agent):
    results = [None, "bad_entry", 42, _make_result(title="Good Title")]
    merged = agent._merge_results(results)
    assert merged["title"] == "Good Title"


def test_merge_list_ignores_empty_strings(agent):
    results = [_make_result(eligibility_criteria=["", "  ", "Valid Criterion"])]
    merged = agent._merge_results(results)
    assert "Valid Criterion" in merged["eligibility_criteria"]
    assert "" not in merged["eligibility_criteria"]


# ── _extract_chunk ─────────────────────────────────────────────────────────────

def test_extract_chunk_returns_llm_result(agent):
    expected = {"title": "Test Tender", "scope_of_work": "Build a bridge"}
    agent.llm = MagicMock()
    agent.llm.generate_json.return_value = expected
    result = agent._extract_chunk("chunk text here", 1)
    assert result == expected


def test_extract_chunk_returns_empty_dict_on_llm_exception(agent):
    agent.llm = MagicMock()
    agent.llm.generate_json.side_effect = RuntimeError("LLM unavailable")
    result = agent._extract_chunk("chunk text here", 1)
    assert result == {}


def test_extract_chunk_returns_empty_dict_on_empty_llm_response(agent):
    agent.llm = MagicMock()
    agent.llm.generate_json.return_value = {}
    result = agent._extract_chunk("chunk text here", 1)
    assert result == {}


# ── process — entry-point validation ─────────────────────────────────────────

def test_process_fails_with_no_input(agent):
    result = agent.process({})
    assert result["status"] == STATUS_FAILED
    assert result.get("extracted") is None


def test_process_fails_with_text_too_short(agent):
    result = agent.process({"tender": "short"})
    assert result["status"] == STATUS_FAILED


def test_process_fails_with_whitespace_only(agent):
    result = agent.process({"tender": "   \n\n  "})
    assert result["status"] == STATUS_FAILED
