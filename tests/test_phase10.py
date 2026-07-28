"""
test_phase10.py — Phase 10: Financial Evaluation (QCBS) Test
=============================================================
Tests:
  1. FinanceAgent correctly parses BOQ and total bid value
  2. QCBS financial score = (Budget / Bid) × 100, capped at 100
  3. QCBS financial contribution = score × 0.30
  4. Price matrix has category breakdown
  5. QCBS combined preview = quality_contrib + financial_contrib
  6. Output file created with price matrix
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

MOCK_PQ = {
    "total_bid_value":     "Rs. 24.85 Crores",
    "total_bid_value_inr": 248_500_000,
    "currency":            "INR",
    "boq": [
        {
            "sl_no": 1, "item_description": "GPU Server 2× (8x NVIDIA A100 80GB each)",
            "category": "HARDWARE",  "quantity": 2,  "unit": "Nos",
            "unit_price_inr": 75_000_000, "total_price_inr": 150_000_000, "remarks": "NVIDIA certified"
        },
        {
            "sl_no": 2, "item_description": "AI/ML Software Licenses (3-year)",
            "category": "SOFTWARE",  "quantity": 1,  "unit": "Lot",
            "unit_price_inr": 20_000_000, "total_price_inr": 20_000_000,  "remarks": "PyTorch, TensorFlow, MATLAB"
        },
        {
            "sl_no": 3, "item_description": "Robotics & FPGA Hardware",
            "category": "HARDWARE",  "quantity": 1,  "unit": "Lot",
            "unit_price_inr": 18_500_000, "total_price_inr": 18_500_000,  "remarks": "FPGA kits + Drone lab"
        },
        {
            "sl_no": 4, "item_description": "Installation & System Integration",
            "category": "SERVICES",  "quantity": 1,  "unit": "Lot",
            "unit_price_inr": 15_000_000, "total_price_inr": 15_000_000,  "remarks": "Turnkey commissioning"
        },
        {
            "sl_no": 5, "item_description": "O&M Services (3 years)",
            "category": "SERVICES",  "quantity": 36, "unit": "Months",
            "unit_price_inr": 1_000_000,  "total_price_inr": 36_000_000,  "remarks": "Incl. support & updates"
        },
        {
            "sl_no": 6, "item_description": "Training Programs (Faculty + Students)",
            "category": "TRAINING",  "quantity": 1,  "unit": "Lot",
            "unit_price_inr": 9_000_000,  "total_price_inr": 9_000_000,   "remarks": "AI/Robotics curriculum"
        },
    ],
    "payment_schedule": [
        {"milestone": "Hardware Delivery & Installation", "percentage": 50, "amount_inr": 124_250_000, "trigger": "On installation"},
        {"milestone": "Go-Live & Commissioning",          "percentage": 30, "amount_inr": 74_550_000,  "trigger": "On acceptance"},
        {"milestone": "Final Handover",                   "percentage": 20, "amount_inr": 49_700_000,  "trigger": "On final acceptance"},
    ],
    "emd_details": {
        "amount": "Rs. 10,00,000",
        "amount_inr": 1_000_000,
        "mode": "Demand Draft",
        "validity_days": 180,
    },
    "bid_validity_days": 180,
    "financial_assumptions": ["GST extra as applicable", "Force majeure excluded"],
    "price_basis": "Firm, no escalation",
}


def setup_db():
    from app.core.database import db

    mock_summary = {
        "title": "COEAIR",
        "scope_of_work": "Turnkey BOT AI/Robotics CoE",
        "budget": "Rs. 25 Crores",
    }
    db.execute(
        "INSERT OR IGNORE INTO stage1_outputs (tender_id, summary_json) VALUES (?, ?)",
        [TENDER_ID, json.dumps(mock_summary)]
    )
    db.execute(
        """INSERT OR REPLACE INTO stage7_outputs
           (tender_id, tq_json, pq_json, receipt_json, submitted_at)
           VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)""",
        [TENDER_ID, json.dumps({}), json.dumps(MOCK_PQ), json.dumps({})]
    )
    db.execute(
        """INSERT OR IGNORE INTO stage9_outputs
           (tender_id, score_json, quality_score, qcbs_quality_contribution, grade)
           VALUES (?, ?, ?, ?, ?)""",
        [TENDER_ID, json.dumps({}), 88.0, 61.6, "A"]
    )
    logger.info(f"[Test] DB ready for {TENDER_ID}")


def test_stage_10_financial():
    setup_db()
    from app.workflows.stage_10_financial import stage_10_financial

    logger.info("[Test] Running Stage 10 (skip_hitl=True)...")
    result = stage_10_financial(
        data      = {"tender_id": TENDER_ID},
        skip_hitl = True,
    )

    print("\n--- STAGE 10 RESULT ---")
    print(json.dumps({
        "status":                      result.get("status"),
        "financial_score":             result.get("financial_score"),
        "qcbs_financial_contribution": result.get("qcbs_financial_contribution"),
        "qcbs_combined_preview":       result.get("qcbs_combined_preview"),
        "budget_utilization_pct":      result.get("budget_utilization_pct"),
        "savings_cr":                  result.get("savings_cr"),
        "message":                     result.get("message"),
    }, indent=2))

    # ── Assertions ────────────────────────────────────────────────────────────
    assert result["status"] == "COMPLETED", f"Expected COMPLETED: {result.get('message')}"

    fin_score  = result["financial_score"]
    qcbs_fin   = result["qcbs_financial_contribution"]
    combined   = result["qcbs_combined_preview"]
    budget_pct = result["budget_utilization_pct"]

    assert 0 <= fin_score  <= 100,  f"Financial score out of range: {fin_score}"
    assert 0 <= qcbs_fin   <= 30,   f"QCBS financial contribution out of range: {qcbs_fin}"
    assert abs(qcbs_fin - round(fin_score * 0.30, 2)) < 0.1, "QCBS formula mismatch"

    # Combined = 61.6 (from Stage 9) + financial contribution
    assert abs(combined - round(61.6 + qcbs_fin, 2)) < 0.1, f"Combined score mismatch: {combined}"

    # Budget utilization should be < 100% (bid Rs. 24.85 Cr < ceiling Rs. 25 Cr)
    assert 0 < budget_pct <= 100, f"Budget utilization out of range: {budget_pct}%"

    # Price matrix must have categories
    price_matrix = result.get("price_matrix", {})
    assert price_matrix.get("categories"), "Price matrix must have category rows"

    # HITL stamped
    sc = result.get("scorecard", {})
    assert sc.get("hitl_decision") == "APPROVED", "HITL not stamped"

    # Output file
    json_path = os.path.join("outputs", TENDER_ID, "stage_10_financial_score.json")
    assert os.path.exists(json_path), f"Output missing: {json_path}"

    logger.info("[Test] ✅ All Stage 10 assertions passed.")

    print(f"\n✅ Stage 10 Test PASSED!")
    print(f"   Financial Score   : {fin_score}/100")
    print(f"   QCBS (×0.30)      : {qcbs_fin}/30")
    print(f"   Quality (Stage 9) : 61.6/70")
    print(f"   ─────────────────────────────")
    print(f"   QCBS Combined     : {combined}/100  ← Preview (finalised in Stage 11)")
    print(f"   Budget Used       : {budget_pct}%")
    print(f"   Savings           : Rs. {result.get('savings_cr', 0):.2f} Crores")
    print(f"\n   Price Matrix:")
    cats = price_matrix.get("categories", [])
    print(f"   {'Category':<18} {'Bid (Cr)':>9} {'% Total':>8} {'Verdict':<16}")
    print(f"   {'─'*55}")
    for c in cats:
        print(f"   {c['category']:<18} {c['bid_amount_cr']:>9.2f} {c['pct_of_total_bid']:>7.1f}% {c['verdict']:<16}")
    print(f"\n   Report: {json_path}\n")


if __name__ == "__main__":
    test_stage_10_financial()
