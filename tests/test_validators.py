"""
Unit tests for app/guardrails/validators.py

Covers:
  - validate_tender_extraction
  - validate_scores
  - validate_qcbs_formula
"""
import pytest
from app.guardrails.validators import (
    validate_tender_extraction,
    validate_scores,
    validate_qcbs_formula,
)

VALID_EXTRACTION = {
    "title":                  "Solar Plant Tender",
    "scope_of_work":          "Supply and install 100 kW solar plant",
    "eligibility_criteria":   ["5 years experience", "ISO 9001"],
    "technical_requirements": ["22% efficiency panels"],
    "timeline":               "90 days",
    "budget":                 "INR 1.2 Crores",
    "special_conditions":     ["MNRE compliance"],
}


# ── validate_tender_extraction ────────────────────────────────────────────────

def test_valid_extraction_passes():
    r = validate_tender_extraction(VALID_EXTRACTION)
    assert r["valid"] is True
    assert r["errors"] == []


def test_missing_title_is_an_error():
    data = {k: v for k, v in VALID_EXTRACTION.items() if k != "title"}
    r = validate_tender_extraction(data)
    assert r["valid"] is False
    assert any("title" in e for e in r["errors"])


def test_missing_scope_is_an_error():
    data = {k: v for k, v in VALID_EXTRACTION.items() if k != "scope_of_work"}
    r = validate_tender_extraction(data)
    assert r["valid"] is False


def test_missing_eligibility_criteria_is_an_error():
    data = {k: v for k, v in VALID_EXTRACTION.items() if k != "eligibility_criteria"}
    r = validate_tender_extraction(data)
    assert r["valid"] is False


def test_list_field_wrong_type_is_error():
    data = {**VALID_EXTRACTION, "eligibility_criteria": "should be a list"}
    r = validate_tender_extraction(data)
    assert r["valid"] is False
    assert any("eligibility_criteria" in e for e in r["errors"])


def test_technical_requirements_wrong_type_is_error():
    data = {**VALID_EXTRACTION, "technical_requirements": {"key": "val"}}
    r = validate_tender_extraction(data)
    assert r["valid"] is False


def test_empty_title_produces_warning_not_error():
    data = {**VALID_EXTRACTION, "title": ""}
    r = validate_tender_extraction(data)
    assert r["valid"] is True
    assert any("title" in w for w in r["warnings"])


def test_empty_scope_produces_warning():
    data = {**VALID_EXTRACTION, "scope_of_work": ""}
    r = validate_tender_extraction(data)
    assert r["valid"] is True
    assert any("scope" in w for w in r["warnings"])


def test_empty_eligibility_list_produces_warning():
    data = {**VALID_EXTRACTION, "eligibility_criteria": []}
    r = validate_tender_extraction(data)
    assert r["valid"] is True
    assert any("eligibility" in w for w in r["warnings"])


def test_empty_budget_produces_warning():
    data = {**VALID_EXTRACTION, "budget": ""}
    r = validate_tender_extraction(data)
    assert r["valid"] is True
    assert any("budget" in w for w in r["warnings"])


def test_empty_dict_is_invalid():
    r = validate_tender_extraction({})
    assert r["valid"] is False


def test_none_is_invalid():
    r = validate_tender_extraction(None)
    assert r["valid"] is False


def test_multiple_missing_fields_all_reported():
    data = {"title": "Only field"}
    r = validate_tender_extraction(data)
    assert r["valid"] is False
    # Should report all 6 missing fields
    assert len(r["errors"]) >= 6


# ── validate_scores ───────────────────────────────────────────────────────────

def test_valid_scores_pass():
    scores = [{"vendor_id": "V1", "tq_score": 75.0, "pq_score": 80.0}]
    r = validate_scores(scores)
    assert r["valid"] is True
    assert r["errors"] == []


def test_score_above_100_is_error():
    scores = [{"vendor_id": "V1", "tq_score": 110.0, "pq_score": 80.0}]
    r = validate_scores(scores)
    assert r["valid"] is False
    assert len(r["errors"]) > 0


def test_score_below_0_is_error():
    scores = [{"vendor_id": "V1", "tq_score": -5.0, "pq_score": 80.0}]
    r = validate_scores(scores)
    assert r["valid"] is False


def test_score_at_boundary_0_passes():
    scores = [{"vendor_id": "V1", "tq_score": 0.0, "pq_score": 0.0}]
    r = validate_scores(scores)
    assert r["valid"] is True


def test_score_at_boundary_100_passes():
    scores = [{"vendor_id": "V1", "tq_score": 100.0, "pq_score": 100.0}]
    r = validate_scores(scores)
    assert r["valid"] is True


def test_multiple_vendors_all_valid():
    scores = [
        {"vendor_id": "V1", "tq_score": 70.0, "pq_score": 65.0},
        {"vendor_id": "V2", "tq_score": 85.0, "pq_score": 90.0},
        {"vendor_id": "V3", "tq_score": 55.5, "pq_score": 60.0},
    ]
    r = validate_scores(scores)
    assert r["valid"] is True


def test_multiple_vendors_one_invalid():
    scores = [
        {"vendor_id": "V1", "tq_score": 70.0, "pq_score": 65.0},
        {"vendor_id": "V2", "tq_score": 200.0, "pq_score": 90.0},
    ]
    r = validate_scores(scores)
    assert r["valid"] is False
    assert any("V2" in e for e in r["errors"])


def test_empty_scores_list_is_valid():
    r = validate_scores([])
    assert r["valid"] is True


# ── validate_qcbs_formula ─────────────────────────────────────────────────────

def test_qcbs_formula_correct():
    # 0.7 * 80 + 0.3 * 60 = 56 + 18 = 74
    assert validate_qcbs_formula(q=80.0, f=60.0, final=74.0) is True


def test_qcbs_formula_incorrect():
    assert validate_qcbs_formula(q=80.0, f=60.0, final=50.0) is False


def test_qcbs_formula_within_default_tolerance():
    # 0.7*80 + 0.3*60 = 74.0; provide 74.005 → within 0.01 tolerance
    assert validate_qcbs_formula(q=80.0, f=60.0, final=74.005) is True


def test_qcbs_formula_outside_tolerance():
    # 74.0 + 0.02 is beyond 0.01
    assert validate_qcbs_formula(q=80.0, f=60.0, final=74.02) is False


def test_qcbs_formula_zero_scores():
    assert validate_qcbs_formula(q=0.0, f=0.0, final=0.0) is True


def test_qcbs_formula_perfect_100():
    assert validate_qcbs_formula(q=100.0, f=100.0, final=100.0) is True


def test_qcbs_formula_custom_tolerance():
    # 74.05 is outside default (0.01) but inside 0.1
    assert validate_qcbs_formula(q=80.0, f=60.0, final=74.05, tolerance=0.1) is True


def test_qcbs_typical_tender_scenario():
    # TQ = 85, FQ = 70 → 0.7*85 + 0.3*70 = 59.5 + 21 = 80.5
    assert validate_qcbs_formula(q=85.0, f=70.0, final=80.5) is True
