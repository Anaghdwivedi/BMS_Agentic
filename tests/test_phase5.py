"""
Test Phase 5 — Corrigendum Processing
=====================================
Usage: python tests/test_phase5.py
"""
import sys
import os
import json

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app.workflows.stage_5_corrigendum import stage_5_corrigendum, finalize_stage_5
from app.core.database import db
from app.core.logger import get_logger

logger = get_logger(__name__)

def setup_test_data(tender_id: str):
    """Insert a mock Stage 1 summary for testing."""
    summary = {
        "title": "Center of Excellence in AI & Robotics (COEAIR)",
        "scope_of_work": "Design and development of AI systems.",
        "eligibility_criteria": [
            "Company must have 5 years experience.",
            "Turnover > 10 Cr."
        ],
        "technical_requirements": [
            "GPU Server with 8x A100",
            "High speed networking"
        ],
        "timeline": "12 months from award",
        "budget": "Rs. 25 Crores",
        "special_conditions": []
    }
    
    db.execute(
        "INSERT OR REPLACE INTO stage1_outputs (tender_id, summary_json) VALUES (?, ?)",
        [tender_id, json.dumps(summary)]
    )
    logger.info(f"[Test] Setup mock summary for {tender_id}")

def run_test():
    tender_id = "TENDER_COEAIR_001"
    # Test expects a PDF path to be passed as an env var or arg — no hardcoded filename.
    pdf_path = os.environ.get("TEST_TENDER_PDF")
    if not pdf_path or not os.path.exists(pdf_path):
        logger.error("[Test] Set TEST_TENDER_PDF env var to a valid tender PDF path.")
        return
    
    # 1. Setup
    setup_test_data(tender_id)
    
    # 2. Run Workflow
    logger.info("[Test] Running stage_5_corrigendum workflow...")
    result = stage_5_corrigendum({
        "tender_id": tender_id,
        "corrigendum_pdf_path": pdf_path
    })
    
    print("\n--- WORKFLOW RESULT ---")
    print(json.dumps(result, indent=2))
    
    if result["status"] == "WAITING_FOR_HITL":
        logger.info("[Test] Workflow successfully blocked for HITL. Simulating approval...")
        
        # 3. Simulate Human Approval
        approval_result = finalize_stage_5(tender_id, is_approved=True, reviewer_id="test_admin")
        
        print("\n--- APPROVAL RESULT ---")
        print(json.dumps(approval_result, indent=2))
        
        # 4. Verify DB State
        final_row = db.fetch("SELECT * FROM stage5_outputs WHERE tender_id = ?", [tender_id])
        if final_row:
            logger.info("[Test] ✅ DB updated with approved corrigendum data.")
            # print(f"Updated Summary: {final_row['updated_summary_json'][:200]}...")
        else:
            logger.error("[Test] ❌ Final DB update failed.")
    else:
        logger.error(f"[Test] ❌ Workflow failed or didn't hit HITL block: {result.get('message')}")

if __name__ == "__main__":
    run_test()
