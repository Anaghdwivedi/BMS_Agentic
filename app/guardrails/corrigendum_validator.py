"""
Corrigendum Validator
=====================
Location: app/guardrails/corrigendum_validator.py

Guardrail logic to ensure the corrigendum semantic diff is valid and complete.
"""
from app.core.logger import get_logger

logger = get_logger(__name__)

def validate_corrigendum_output(changes: list[dict], original_summary: dict) -> dict:
    """
    Validates the structured changes extracted from a corrigendum.
    
    Args:
        changes: List of change dicts from LLM diff
        original_summary: The original Stage 1 tender summary JSON
        
    Returns:
        dict: {"valid": bool, "errors": list[str]}
    """
    errors = []
    
    # 1. Check if any changes were detected
    if not changes:
        return {
            "valid": False,
            "errors": ["No changes detected — likely a parse failure or the document contains no amendments."]
        }
    
    # 2. Individual change validation
    for i, c in enumerate(changes):
        prefix = f"Change {i+1} ('{c.get('clause', 'Unknown')}')"
        
        if not c.get("clause"):
            errors.append(f"{prefix}: Missing clause identifier.")
        
        if not c.get("summary"):
            errors.append(f"{prefix}: Missing plain-English summary.")
            
        if c.get("severity") not in ["CRITICAL", "MINOR", "INFO"]:
            errors.append(f"{prefix}: Invalid severity value '{c.get('severity')}'.")
            
        if "change_type" not in c or c.get("change_type") not in ["MODIFIED", "ADDED", "REMOVED"]:
            errors.append(f"{prefix}: Missing or invalid change_type.")

    # 3. Cross-check against original summary fields
    eligibility_changes = [c for c in changes if c.get("affects_eligibility")]
    if eligibility_changes and not original_summary.get("eligibility_criteria"):
        # Note: Original field is "eligibility_criteria" in stage 1 schema
        logger.warning("[Validator] Eligibility change detected but original summary has no eligibility_criteria field.")

    return {
        "valid": len(errors) == 0,
        "errors": errors
    }
