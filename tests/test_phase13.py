"""
test_phase13.py — Phase 13: Final Output & Reporting Tests
============================================================
Tests Stage 13:
  1. Compiles data from Stages 8-12.
  2. Generates HTML evaluation report.
  3. (Optional) Generates PDF evaluation report.
  4. Final HITL approval gate.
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

TENDER_ID = "TENDER_TEST_S13"

def _setup_mock_data():
    """Setup all prerequisite data in the DB for Stage 13."""
    from app.core.database import db
    
    # 1. Tender Summary
    summary = {"title": "Test AI Robotics Center", "id": TENDER_ID}
    db.execute("INSERT OR REPLACE INTO stage1_outputs (tender_id, summary_json) VALUES (?, ?)", [TENDER_ID, json.dumps(summary)])

    # 2. Stage 9 Technical
    s9 = {
        "dimension_scores": [
            {"name": "Architecture", "max_score": 40, "awarded_score": 35},
            {"name": "Team", "max_score": 30, "awarded_score": 25},
            {"name": "Support", "max_score": 30, "awarded_score": 28}
        ],
        "quality_score": 88.0
    }
    db.execute("INSERT OR REPLACE INTO stage9_outputs (tender_id, score_json, quality_score, qcbs_quality_contribution, grade) VALUES (?, ?, ?, ?, ?)", 
               [TENDER_ID, json.dumps(s9), 88.0, 61.6, "A"])

    # 3. Stage 10 Financial
    s10 = {
        "financial_score": 100.0,
        "budget_utilization_pct": 95.0,
        "price_matrix": {
            "categories": [
                {"category": "Hardware", "bid_amount_inr": 150000000, "pct_of_total_bid": 60, "verdict": "Competitive"},
                {"category": "Software", "bid_amount_inr": 100000000, "pct_of_total_bid": 40, "verdict": "Fair"}
            ]
        }
    }
    db.execute("INSERT OR REPLACE INTO stage10_outputs (tender_id, score_json, financial_score, qcbs_financial_contribution, total_bid_value_inr, budget_utilization_pct) VALUES (?, ?, ?, ?, ?, ?)",
               [TENDER_ID, json.dumps(s10), 100.0, 30.0, 250000000, 95.0])

    # 4. Stage 11 Decision
    s11 = {
        "award_narrative": "The bidder demonstrates exceptional technical capability and pricing efficiency.",
        "conditions": ["Performance bond required"],
        "next_steps": ["Issue LOI", "Contract negotiation"]
    }
    db.execute("INSERT OR REPLACE INTO stage11_outputs (tender_id, report_json, final_qcbs_score, award_decision) VALUES (?, ?, ?, ?)",
               [TENDER_ID, json.dumps(s11), 91.6, "AWARD"])

    # 5. Stage 12 Reflection
    s12 = {
        "is_clean": True,
        "critical_failures": [],
        "warning_flags": [],
        "validated_scores": {
            "final_qcbs_score": 91.6,
            "quality_score": 88.0,
            "quality_contribution": 61.6,
            "financial_score": 100.0,
            "financial_contribution": 30.0,
            "total_bid_cr": 25.0,
            "budget_ceiling_cr": 26.0,
            "grade": "A",
            "eligibility_status": "ELIGIBLE",
            "award_decision": "AWARD"
        },
        "hitl_reviewer": "Test-Reflector"
    }
    db.execute("INSERT OR REPLACE INTO stage12_outputs (tender_id, report_json, is_clean) VALUES (?, ?, ?)",
               [TENDER_ID, json.dumps(s12), 1])

def test_report_generation():
    _setup_mock_data()
    from app.workflows.stage_13_report import stage_13_report

    print(f"\n[Test] Running Stage 13 Reporting for {TENDER_ID}...")
    result = stage_13_report({"tender_id": TENDER_ID}, skip_hitl=True)

    assert result["status"] == "COMPLETED"
    assert "report_path" in result
    assert result["summary"]["final_qcbs_score"] == 91.6
    
    report_path = result["report_path"]
    assert os.path.exists(report_path)
    
    print(f"✅ Stage 13 Test PASSED!")
    print(f"   Final Report: {report_path}")
    print(f"   Award Decision: {result['summary']['award_decision']}\n")

if __name__ == "__main__":
    try:
        test_report_generation()
    except Exception as e:
        logger.error(f"Test failed: {e}")
        sys.exit(1)
    finally:
        # Cleanup
        from app.core.database import db
        for table in ["stage1_outputs", "stage9_outputs", "stage10_outputs", "stage11_outputs", "stage12_outputs", "stage13_outputs"]:
            db.execute(f"DELETE FROM {table} WHERE tender_id = ?", [TENDER_ID])
