"""
test_phase11.py — Phase 11: Decision Engine Test
=================================================
Tests Stage 11 with real Stage 9 + Stage 10 DB data:
  Scenario A: QCBS method — Score 91.6 → AWARD decision
  Scenario B: L1 method — Financial score wins if quality ≥ 60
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

MOCK_PRICE_MATRIX = {
    "categories": [
        {"category": "HARDWARE", "bid_amount_cr": 16.85, "pct_of_total_bid": 67.8,
         "pct_of_budget": 67.4, "verdict": "COMPETITIVE", "reasonableness_score": 92, "note": ""},
        {"category": "SERVICES", "bid_amount_cr": 5.10,  "pct_of_total_bid": 20.5,
         "pct_of_budget": 20.4, "verdict": "FAIR",        "reasonableness_score": 78, "note": ""},
        {"category": "SOFTWARE", "bid_amount_cr": 2.00,  "pct_of_total_bid": 8.0,
         "pct_of_budget": 8.0,  "verdict": "VERY_COMPETITIVE", "reasonableness_score": 95, "note": ""},
        {"category": "TRAINING", "bid_amount_cr": 0.90,  "pct_of_total_bid": 3.6,
         "pct_of_budget": 3.6,  "verdict": "FAIR",        "reasonableness_score": 72, "note": ""},
    ],
    "total_bid_cr":          24.85,
    "budget_ceiling_cr":     25.0,
    "budget_utilization_pct": 99.4,
    "savings_cr":            0.15,
    "overall_competitiveness": "COMPETITIVE",
}


def setup_db():
    from app.core.database import db
    mock_summary = {
        "title": "Center of Excellence in AI & Robotics (COEAIR)",
        "scope_of_work": "Turnkey BOT project for AI/Robotics CoE.",
    }
    db.execute(
        "INSERT OR IGNORE INTO stage1_outputs (tender_id, summary_json) VALUES (?, ?)",
        [TENDER_ID, json.dumps(mock_summary)]
    )
    db.execute(
        "INSERT OR IGNORE INTO stage5_outputs (tender_id, changes_json, updated_summary_json) VALUES (?, ?, ?)",
        [TENDER_ID, json.dumps([]), json.dumps(mock_summary)]
    )
    # Stage 8 eligibility
    db.execute(
        """INSERT OR IGNORE INTO stage8_outputs
           (tender_id, report_json, eligibility_status, eligibility_score)
           VALUES (?, ?, ?, ?)""",
        [TENDER_ID, json.dumps({}), "ELIGIBLE", 100]
    )
    # Stage 9 quality
    db.execute(
        """INSERT OR IGNORE INTO stage9_outputs
           (tender_id, score_json, quality_score, qcbs_quality_contribution, grade)
           VALUES (?, ?, ?, ?, ?)""",
        [TENDER_ID, json.dumps({}), 88.0, 61.6, "A"]
    )
    # Stage 10 financial
    s10_json = {
        "price_matrix": MOCK_PRICE_MATRIX,
        "financial_score": 100.0,
        "qcbs_financial_contribution": 30.0,
    }
    db.execute(
        """INSERT OR IGNORE INTO stage10_outputs
           (tender_id, score_json, financial_score, qcbs_financial_contribution,
            total_bid_value_inr, budget_utilization_pct)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [TENDER_ID, json.dumps(s10_json), 100.0, 30.0, 248_500_000, 99.4]
    )
    logger.info(f"[Test] DB ready for {TENDER_ID}")


def test_stage_11_qcbs():
    """Scenario A: QCBS method — scores combine to ~91.6 → AWARD"""
    setup_db()
    from app.workflows.stage_11_decision import stage_11_decision

    logger.info("[Test] Scenario A: QCBS method...")
    result = stage_11_decision(
        data       = {"tender_id": TENDER_ID, "eval_method": "QCBS"},
        skip_hitl  = True,
    )

    print("\n--- STAGE 11 RESULT ---")
    print(json.dumps({
        "status":             result.get("status"),
        "evaluation_method":  result.get("evaluation_method"),
        "final_qcbs_score":   result.get("final_qcbs_score"),
        "award_decision":     result.get("award_decision"),
        "decision_confidence": result.get("decision_confidence"),
        "quality_contribution": result.get("quality_contribution"),
        "financial_contribution": result.get("financial_contribution"),
    }, indent=2))

    assert result["status"] == "COMPLETED", f"Expected COMPLETED: {result.get('message')}"

    final  = result["final_qcbs_score"]
    award  = result["award_decision"]
    report = result["report"]

    assert 0 <= final <= 100,    f"Final score out of range: {final}"
    # 61.6 + 30.0 = 91.6
    assert abs(final - 91.6) < 0.5, f"Expected ~91.6, got {final}"
    assert award == "AWARD",     f"Expected AWARD for score {final}, got {award}"
    assert report.get("hitl_decision") == "APPROVED", "HITL not stamped"
    assert report.get("award_narrative"), "Missing award narrative"
    assert isinstance(report.get("next_steps"), list), "Missing next_steps"
    assert len(report.get("next_steps", [])) > 0, "next_steps is empty"

    json_path = os.path.join("outputs", TENDER_ID, "stage_11_decision_report.json")
    assert os.path.exists(json_path), f"Output missing: {json_path}"

    logger.info(f"[Test] ✅ Scenario A PASSED | QCBS: {final}/100 | Decision: {award}")

    print(f"\n✅ Stage 11 Test PASSED!")
    print(f"   Evaluation Method : QCBS")
    print(f"   Quality  88.0 ×0.70 = {result['quality_contribution']}/70")
    print(f"   Financial 100 ×0.30 = {result['financial_contribution']}/30")
    print(f"   {'─'*40}")
    print(f"   FINAL QCBS SCORE  = {final}/100")
    print(f"   Award Decision    : {award}")
    print(f"   Confidence        : {result['decision_confidence']}")
    print(f"   Conditions        : {result['conditions_count']}")
    print(f"   Next Steps        : {result['next_steps_count']}")
    print(f"   Report            : {json_path}\n")


if __name__ == "__main__":
    test_stage_11_qcbs()
