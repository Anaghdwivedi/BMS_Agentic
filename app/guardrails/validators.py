"""
Guardrails — Output Validators
==============================
Location: app/guardrails/validators.py

Validates every agent output before passing to next stage.
Called by DocumentAgent (Stage 1), ScoringAgent (Stage 10/11), etc.
"""
from pydantic import BaseModel, field_validator
from typing import Optional


# ── Pydantic Schemas ───────────────────────────────────────────────────────────

class TenderExtractionSchema(BaseModel):
    """Expected output shape from DocumentAgent."""
    title:                  str
    scope_of_work:          str
    eligibility_criteria:   list
    technical_requirements: list
    timeline:               str
    budget:                 str
    special_conditions:     list


class VendorScoreSchema(BaseModel):
    """Score validation for ScoringAgent output."""
    vendor_id: str
    tq_score:  float
    pq_score:  float

    @field_validator("tq_score", "pq_score")
    @classmethod
    def score_in_range(cls, v):
        if not (0.0 <= v <= 100.0):
            raise ValueError(f"Score {v} is out of valid range 0–100")
        return round(v, 2)


# ── Validator Functions ────────────────────────────────────────────────────────

def validate_tender_extraction(data: dict) -> dict:
    """
    Validate DocumentAgent output.

    Checks:
    - All required keys exist
    - List fields are actually lists
    - Warns on empty critical fields

    Returns:
        {
            "valid":    bool,
            "errors":   list[str],   # blocking issues
            "warnings": list[str],   # non-blocking notices
        }
    """
    errors   = []
    warnings = []

    if not data:
        return {
            "valid":    False,
            "errors":   ["Output is empty or None."],
            "warnings": [],
        }

    required_keys = [
        "title",
        "scope_of_work",
        "eligibility_criteria",
        "technical_requirements",
        "timeline",
        "budget",
        "special_conditions",
    ]

    # Check all required keys present
    for key in required_keys:
        if key not in data:
            errors.append(f"Missing required field: '{key}'")

    # Check list fields are lists
    for field in ["eligibility_criteria", "technical_requirements", "special_conditions"]:
        if field in data and not isinstance(data[field], list):
            errors.append(
                f"'{field}' must be a list, got {type(data[field]).__name__}"
            )

    # Warn on empty critical fields
    if "title" in data and not str(data.get("title", "")).strip():
        warnings.append("'title' is empty — tender title not found")

    if "scope_of_work" in data and not str(data.get("scope_of_work", "")).strip():
        warnings.append("'scope_of_work' is empty — scope not clearly defined")

    if "eligibility_criteria" in data:
        if len(data.get("eligibility_criteria", [])) == 0:
            warnings.append("'eligibility_criteria' is empty — no criteria found")

    if "budget" in data and not str(data.get("budget", "")).strip():
        warnings.append("'budget' is empty — budget not mentioned in document")

    if "timeline" in data and not str(data.get("timeline", "")).strip():
        warnings.append("'timeline' is empty — timeline not mentioned")

    return {
        "valid":    len(errors) == 0,
        "errors":   errors,
        "warnings": warnings,
    }


def validate_scores(scores: list[dict]) -> dict:
    """
    Validate ScoringAgent output (Stage 10/11).

    Returns:
        {"valid": bool, "errors": list[str]}
    """
    errors = []

    for s in scores:
        try:
            VendorScoreSchema(**s)
        except Exception as e:
            errors.append(f"Vendor '{s.get('vendor_id', '?')}': {e}")

    return {
        "valid":  len(errors) == 0,
        "errors": errors,
    }


def validate_qcbs_formula(
    q: float,
    f: float,
    final: float,
    tolerance: float = 0.01
) -> bool:
    """
    Verify QCBS formula applied correctly: Final = 0.7Q + 0.3F

    Args:
        q:         Technical score
        f:         Financial score
        final:     Claimed final score
        tolerance: Acceptable floating-point error

    Returns:
        bool: True if formula is correct
    """
    from app.core.constants import QCBS_QUALITY_WEIGHT, QCBS_FINANCIAL_WEIGHT
    expected = (QCBS_QUALITY_WEIGHT * q) + (QCBS_FINANCIAL_WEIGHT * f)
    return abs(expected - final) <= tolerance