"""
test_phase6.py — Phase 6: Bid Preparation Planning Test
=========================================================
Tests the full Stage 6 workflow:
  1. Pre-loads approved Stage 5 data for TENDER_COEAIR_001
  2. Runs stage_6_planning() with --skip-hitl
  3. Verifies JSON output exists with expected structure
"""
import sys
import os
import json
import logging

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

TENDER_ID = "TENDER_COEAIR_001"


def test_stage_6_planning():
    from app.core.database import db
    from app.workflows.stage_6_planning import stage_6_planning

    # Verify Stage 5 data is present in DB (from previous test run)
    row = db.fetch("SELECT updated_summary_json FROM stage5_outputs WHERE tender_id = ?", TENDER_ID)
    if not row:
        logger.warning("[Test] No Stage 5 data found — inserting mock Stage 1 summary for fallback test.")
        mock_summary = {
            "title": "Center of Excellence in AI & Robotics (COEAIR)",
            "scope_of_work": "Turnkey BOT project for AI/Robotics CoE establishment and operation.",
            "eligibility_criteria": [
                "Company in operation for 10 years",
                "Average turnover >= Rs. 20 Cr for last 2 years",
                "ISO 9001:2015, ISO 27001:2022, ISO 45001 required",
                "Must not be blacklisted by any government entity",
                "Experience setting up CoE in AI/ML or Robotics",
                "EMD of Rs. 10 Lakhs required",
            ],
            "technical_requirements": ["GPU Server 8x A100", "FPGA-based Robotics hardware"],
            "timeline": "Submission: 30/03/2026 | Implementation: 6 months | O&M: 3 years + optional 2 years",
            "budget": "Rs. 25 Crores | EMD: Rs. 10 Lakhs | Performance BG: 3%",
            "special_conditions": ["BOT model required", "No advance payment", "Revenue stays with Institute"],
            "corrigendum_applied": True,
        }
        db.execute(
            "INSERT OR IGNORE INTO stage1_outputs (tender_id, summary_json) VALUES (?, ?)",
            [TENDER_ID, json.dumps(mock_summary)]
        )

    logger.info(f"[Test] Running Stage 6 for {TENDER_ID} (skip_hitl=True)...")

    result = stage_6_planning(
        data      = {"tender_id": TENDER_ID},
        skip_hitl = True,
    )

    print("\n--- STAGE 6 RESULT ---")
    print(json.dumps({
        "status":          result.get("status"),
        "checklist_count": result.get("checklist_count"),
        "milestones_count": result.get("milestones_count"),
        "risks_count":     result.get("risks_count"),
        "message":         result.get("message"),
    }, indent=2))

    # ── Assertions ────────────────────────────────────────────────────────────
    assert result["status"] == "COMPLETED", f"Expected COMPLETED, got {result['status']}"

    plan = result.get("output", {})
    assert "checklist"  in plan, "Missing 'checklist' in plan"
    assert "milestones" in plan, "Missing 'milestones' in plan"
    assert "risk_areas" in plan, "Missing 'risk_areas' in plan"
    assert len(plan["checklist"])  >= 3, f"Expected >= 3 checklist items, got {len(plan['checklist'])}"
    assert len(plan["milestones"]) >= 3, f"Expected >= 3 milestones, got {len(plan['milestones'])}"

    # ── Check JSON file was saved ─────────────────────────────────────────────
    json_path = os.path.join("outputs", TENDER_ID, "stage_6_planning.json")
    assert os.path.exists(json_path), f"JSON output not found at: {json_path}"
    logger.info(f"[Test] ✅ JSON saved: {json_path}")

    with open(json_path, "r", encoding="utf-8") as f:
        saved = json.load(f)
    assert "checklist" in saved, "Saved JSON missing 'checklist'"

    logger.info("[Test] ✅ All Stage 6 assertions passed.")
    print(f"\n✅ Stage 6 Test PASSED — Plan saved to: {json_path}\n")


if __name__ == "__main__":
    test_stage_6_planning()
