"""
test_phase12.py — Phase 12: Reflection & Guardrails Tests
==========================================================
Tests Stage 12 with mock DB data:
  Scenario A: Clean pipeline — all rules pass, is_clean = True
  Scenario B: QCBS arithmetic mismatch — R001-R003 detect errors
  Scenario C: Missing data — R020-R024 catch empty fields
  Scenario D: Decision logic violation — R050-R053 catch wrong decision
  Scenario E: Financial integrity — R030-R033 detect budget overflow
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

TENDER_ID = "TENDER_TEST_S12"


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _clean_db():
    """Remove test tender from all tables."""
    from app.core.database import db
    for table in [
        "stage1_outputs", "stage5_outputs", "stage8_outputs",
        "stage9_outputs", "stage10_outputs", "stage11_outputs",
        "stage12_outputs",
    ]:
        db.execute(f"DELETE FROM {table} WHERE tender_id = ?", [TENDER_ID])


def _setup_clean_db():
    """Insert perfectly clean, consistent data across all stages."""
    from app.core.database import db
    _clean_db()

    # Stage 1 / 5 summary
    summary = {
        "title": "Center of Excellence in AI & Robotics (COEAIR)",
        "scope_of_work": "Turnkey BOT project for AI/Robotics CoE.",
        "eligibility_criteria": ["5 years experience", "Turnover > 10 Cr"],
        "technical_requirements": ["A100 GPUs", "100Gbps networking"],
        "timeline": "12 months",
        "budget": "Rs. 25 Crores",
        "special_conditions": [],
    }
    db.execute(
        "INSERT OR REPLACE INTO stage1_outputs (tender_id, summary_json) VALUES (?, ?)",
        [TENDER_ID, json.dumps(summary)]
    )
    db.execute(
        "INSERT OR REPLACE INTO stage5_outputs (tender_id, changes_json, updated_summary_json) VALUES (?, ?, ?)",
        [TENDER_ID, json.dumps([]), json.dumps(summary)]
    )

    # Stage 8 eligibility
    s8_report = {
        "tender_id": TENDER_ID,
        "overall_status": "ELIGIBLE",
        "eligibility_score": 100,
    }
    db.execute(
        """INSERT OR REPLACE INTO stage8_outputs
           (tender_id, report_json, eligibility_status, eligibility_score)
           VALUES (?, ?, ?, ?)""",
        [TENDER_ID, json.dumps(s8_report), "ELIGIBLE", 100]
    )

    # Stage 9 quality (88/100 → 61.6/70)
    s9_scorecard = {
        "tender_id": TENDER_ID,
        "quality_score": 88.0,
        "quality_score_max": 100,
        "qcbs_quality_weight": 0.7,
        "qcbs_quality_contribution": 61.6,
        "grade": "A",
        "dimension_scores": [
            {"id": "experience",    "name": "Experience",    "max_score": 25, "awarded_score": 23.0, "percentage": 92.0},
            {"id": "team",          "name": "Team",          "max_score": 20, "awarded_score": 17.0, "percentage": 85.0},
            {"id": "methodology",   "name": "Methodology",   "max_score": 25, "awarded_score": 21.0, "percentage": 84.0},
            {"id": "understanding", "name": "Understanding", "max_score": 15, "awarded_score": 14.0, "percentage": 93.3},
            {"id": "innovation",    "name": "Innovation",    "max_score": 15, "awarded_score": 13.0, "percentage": 86.7},
        ],
        "strengths": ["Strong experience"], "weaknesses": ["Missing Gantt chart"],
        "overall_assessment": "Strong bid", "hitl_decision": "APPROVED",
    }
    db.execute(
        """INSERT OR REPLACE INTO stage9_outputs
           (tender_id, score_json, quality_score, qcbs_quality_contribution, grade)
           VALUES (?, ?, ?, ?, ?)""",
        [TENDER_ID, json.dumps(s9_scorecard), 88.0, 61.6, "A"]
    )

    # Stage 10 financial (100/100 → 30.0/30)
    price_matrix = {
        "categories": [
            {"category": "HARDWARE", "bid_amount_inr": 168500000, "bid_amount_cr": 16.85,
             "pct_of_total_bid": 67.8, "pct_of_budget": 67.4, "verdict": "COMPETITIVE",
             "reasonableness_score": 92},
            {"category": "SERVICES", "bid_amount_inr": 51000000, "bid_amount_cr": 5.10,
             "pct_of_total_bid": 20.5, "pct_of_budget": 20.4, "verdict": "FAIR",
             "reasonableness_score": 78},
            {"category": "SOFTWARE", "bid_amount_inr": 20000000, "bid_amount_cr": 2.0,
             "pct_of_total_bid": 8.0, "pct_of_budget": 8.0, "verdict": "VERY_COMPETITIVE",
             "reasonableness_score": 95},
            {"category": "TRAINING", "bid_amount_inr": 9000000, "bid_amount_cr": 0.90,
             "pct_of_total_bid": 3.6, "pct_of_budget": 3.6, "verdict": "FAIR",
             "reasonableness_score": 72},
        ],
        "total_bid_inr": 248500000, "total_bid_cr": 24.85,
        "budget_ceiling_cr": 25.0, "budget_utilization_pct": 99.4,
        "savings_inr": 1500000, "savings_cr": 0.15,
    }
    s10_scorecard = {
        "tender_id": TENDER_ID,
        "financial_score": 100.0,
        "qcbs_financial_weight": 0.3,
        "qcbs_financial_contribution": 30.0,
        "total_bid_inr": 248500000,
        "total_bid_cr": 24.85,
        "budget_ceiling_cr": 25.0,
        "budget_utilization_pct": 99.4,
        "savings_cr": 0.15,
        "price_matrix": price_matrix,
        "hitl_decision": "APPROVED",
    }
    db.execute(
        """INSERT OR REPLACE INTO stage10_outputs
           (tender_id, score_json, financial_score, qcbs_financial_contribution,
            total_bid_value_inr, budget_utilization_pct)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [TENDER_ID, json.dumps(s10_scorecard), 100.0, 30.0, 248500000, 99.4]
    )

    # Stage 11 decision (91.6 → AWARD)
    s11_report = {
        "tender_id": TENDER_ID,
        "evaluation_method": "QCBS",
        "quality_score": 88.0,
        "quality_contribution": 61.6,
        "financial_score": 100.0,
        "financial_contribution": 30.0,
        "final_qcbs_score": 91.6,
        "eligibility_status": "ELIGIBLE",
        "eligibility_score": 100.0,
        "award_decision": "AWARD",
        "decision_confidence": "HIGH",
        "award_narrative": (
            "The Center of Excellence in AI & Robotics (COEAIR) tender bid "
            "achieves a final QCBS score of 91.6 out of 100. "
            "The AWARD decision is confirmed. "
            "Total bid value of Rs. 24.85 Crores is within budget."
        ),
        "conditions": [],
        "risk_flags": ["Monitor delivery timelines"],
        "next_steps": ["Issue LOI within 7 days", "Finalize contract"],
        "hitl_decision": "APPROVED",
    }
    db.execute(
        """INSERT OR REPLACE INTO stage11_outputs
           (tender_id, report_json, final_qcbs_score, evaluation_method,
            award_decision, decision_confidence)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [TENDER_ID, json.dumps(s11_report), 91.6, "QCBS", "AWARD", "HIGH"]
    )

    logger.info(f"[Test] Clean DB setup complete for {TENDER_ID}")


# ─────────────────────────────────────────────────────────────────────────────
# SCENARIO A: Clean pipeline — everything passes
# ─────────────────────────────────────────────────────────────────────────────

def test_scenario_a_clean():
    """All rules pass → is_clean = True, 0 critical failures."""
    _setup_clean_db()
    from app.workflows.stage_12_reflection import stage_12_reflection

    logger.info("[Test] Scenario A: Clean pipeline...")
    result = stage_12_reflection(
        data={"tender_id": TENDER_ID},
        skip_hitl=True,
    )

    assert result["status"] == "COMPLETED", f"Expected COMPLETED: {result.get('message')}"
    assert result["is_clean"] is True, f"Expected is_clean=True, got {result['is_clean']}"
    assert result["critical_count"] == 0, f"Expected 0 critical, got {result['critical_count']}"
    assert result["total_rules"] > 20, f"Expected >20 rules, got {result['total_rules']}"

    # Validated scores should match
    vs = result["validated_scores"]
    assert abs(vs["quality_score"] - 88.0) < 0.01
    assert abs(vs["financial_score"] - 100.0) < 0.01
    assert abs(vs["final_qcbs_score"] - 91.6) < 0.01
    assert vs["award_decision"] == "AWARD"

    # Output file
    json_path = os.path.join("outputs", TENDER_ID, "stage_12_validation_report.json")
    assert os.path.exists(json_path), f"Output missing: {json_path}"

    logger.info(f"[Test] ✅ Scenario A PASSED | Clean: {result['is_clean']} | "
                f"Rules: {result['total_rules']} passed: {result['passed_count']}")
    print(f"\n✅ Scenario A: Clean pipeline — PASSED")
    print(f"   Rules: {result['total_rules']} | Passed: {result['passed_count']} | "
          f"Failed: {result['failed_count']} | Clean: ✅")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# SCENARIO B: QCBS arithmetic mismatch
# ─────────────────────────────────────────────────────────────────────────────

def test_scenario_b_arithmetic_error():
    """Corrupt Stage 11 final score → R003 should catch it."""
    _setup_clean_db()
    from app.core.database import db

    # Corrupt Stage 11: set final_qcbs_score to 95.0 (should be 91.6)
    corrupted_report = {
        "tender_id": TENDER_ID,
        "evaluation_method": "QCBS",
        "quality_score": 88.0,
        "quality_contribution": 61.6,
        "financial_score": 100.0,
        "financial_contribution": 30.0,
        "final_qcbs_score": 95.0,  # WRONG: should be 91.6
        "eligibility_status": "ELIGIBLE",
        "eligibility_score": 100.0,
        "award_decision": "AWARD",
        "award_narrative": "AWARD decision for COEAIR with score 95.0. Rs. 24.85 Crores.",
        "next_steps": ["Issue LOI"], "hitl_decision": "APPROVED",
    }
    db.execute(
        """UPDATE stage11_outputs SET report_json = ?, final_qcbs_score = ?
           WHERE tender_id = ?""",
        [json.dumps(corrupted_report), 95.0, TENDER_ID]
    )

    from app.workflows.stage_12_reflection import stage_12_reflection
    result = stage_12_reflection(
        data={"tender_id": TENDER_ID},
        skip_hitl=True,
    )

    assert result["status"] == "COMPLETED"
    assert result["is_clean"] is False, f"Expected is_clean=False (arithmetic error)"
    assert result["critical_count"] >= 1, f"Expected ≥1 critical, got {result['critical_count']}"

    # R003 should fail
    report = result["validation_report"]
    r003_fails = [r for r in report["critical_failures"] if r["rule_id"] == "R003"]
    assert len(r003_fails) >= 1, "R003 (Final QCBS arithmetic) should have failed"

    logger.info(f"[Test] ✅ Scenario B PASSED | Critical errors detected: {result['critical_count']}")
    print(f"\n✅ Scenario B: Arithmetic error detection — PASSED")
    print(f"   R003 caught: final_score 95.0 ≠ 61.6+30.0=91.6")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# SCENARIO C: Missing data
# ─────────────────────────────────────────────────────────────────────────────

def test_scenario_c_missing_data():
    """Empty narrative and next_steps → R022, R023 should catch it."""
    _setup_clean_db()
    from app.core.database import db

    sparse_report = {
        "tender_id": TENDER_ID,
        "evaluation_method": "QCBS",
        "quality_score": 88.0,
        "quality_contribution": 61.6,
        "financial_score": 100.0,
        "financial_contribution": 30.0,
        "final_qcbs_score": 91.6,
        "eligibility_status": "ELIGIBLE",
        "award_decision": "AWARD",
        "award_narrative": "",     # EMPTY
        "next_steps": [],          # EMPTY
        "hitl_decision": "APPROVED",
    }
    db.execute(
        "UPDATE stage11_outputs SET report_json = ? WHERE tender_id = ?",
        [json.dumps(sparse_report), TENDER_ID]
    )

    from app.workflows.stage_12_reflection import stage_12_reflection
    result = stage_12_reflection(
        data={"tender_id": TENDER_ID},
        skip_hitl=True,
    )

    assert result["status"] == "COMPLETED"
    report = result["validation_report"]
    warn_ids = {w["rule_id"] for w in report["warning_flags"]}

    assert "R022" in warn_ids, "R022 (narrative empty) should warn"
    assert "R023" in warn_ids, "R023 (next_steps empty) should warn"

    logger.info(f"[Test] ✅ Scenario C PASSED | Warnings: {result['warning_count']}")
    print(f"\n✅ Scenario C: Missing data detection — PASSED")
    print(f"   R022 (empty narrative) + R023 (empty next_steps) caught")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# SCENARIO D: Decision logic violation
# ─────────────────────────────────────────────────────────────────────────────

def test_scenario_d_decision_logic():
    """Set award_decision=AWARD but score=45 → R050 + R013 should fail."""
    _setup_clean_db()
    from app.core.database import db

    bad_report = {
        "tender_id": TENDER_ID,
        "evaluation_method": "QCBS",
        "quality_score": 40.0,
        "quality_contribution": 28.0,
        "financial_score": 56.67,
        "financial_contribution": 17.0,
        "final_qcbs_score": 45.0,
        "eligibility_status": "ELIGIBLE",
        "award_decision": "AWARD",  # WRONG: score 45 < 70
        "award_narrative": "AWARD decision for COEAIR. Score 45.0. Rs. 24.85 Crores.",
        "next_steps": ["Issue LOI"], "hitl_decision": "APPROVED",
    }
    db.execute(
        """UPDATE stage11_outputs SET report_json = ?, final_qcbs_score = ?,
           award_decision = ? WHERE tender_id = ?""",
        [json.dumps(bad_report), 45.0, "AWARD", TENDER_ID]
    )

    from app.workflows.stage_12_reflection import stage_12_reflection
    result = stage_12_reflection(
        data={"tender_id": TENDER_ID},
        skip_hitl=True,
    )

    assert result["status"] == "COMPLETED"
    assert result["is_clean"] is False

    crit_ids = {c["rule_id"] for c in result["validation_report"]["critical_failures"]}
    assert "R050" in crit_ids, "R050 (AWARD requires ≥70) should fail"
    assert "R013" in crit_ids, "R013 (Award vs threshold) should fail"

    logger.info(f"[Test] ✅ Scenario D PASSED | Decision logic errors: {result['critical_count']}")
    print(f"\n✅ Scenario D: Decision logic violation — PASSED")
    print(f"   R050 (AWARD with score 45<70) + R013 (threshold mismatch) caught")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# SCENARIO E: Financial integrity — budget overflow
# ─────────────────────────────────────────────────────────────────────────────

def test_scenario_e_budget_overflow():
    """Total bid exceeds budget → R030 should fail."""
    _setup_clean_db()
    from app.core.database import db

    # Corrupt the financial scorecard: bid higher than budget
    bad_s10 = {
        "tender_id": TENDER_ID,
        "financial_score": 92.59,
        "qcbs_financial_contribution": 27.78,
        "total_bid_inr": 270000000,  # 27 Cr > 25 Cr budget
        "total_bid_cr": 27.0,
        "budget_ceiling_cr": 25.0,
        "budget_utilization_pct": 108.0,
        "savings_cr": -2.0,
        "price_matrix": {"categories": []},
        "hitl_decision": "APPROVED",
    }
    db.execute(
        """UPDATE stage10_outputs SET score_json = ?, financial_score = ?,
           qcbs_financial_contribution = ?, total_bid_value_inr = ?,
           budget_utilization_pct = ? WHERE tender_id = ?""",
        [json.dumps(bad_s10), 92.59, 27.78, 270000000, 108.0, TENDER_ID]
    )

    from app.workflows.stage_12_reflection import stage_12_reflection
    result = stage_12_reflection(
        data={"tender_id": TENDER_ID},
        skip_hitl=True,
    )

    assert result["status"] == "COMPLETED"
    crit_ids = {c["rule_id"] for c in result["validation_report"]["critical_failures"]}
    assert "R030" in crit_ids, "R030 (bid exceeds budget) should fail"

    logger.info(f"[Test] ✅ Scenario E PASSED | Budget overflow detected")
    print(f"\n✅ Scenario E: Budget overflow detection — PASSED")
    print(f"   R030 (bid Rs. 27 Cr > budget Rs. 25 Cr) caught")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    all_pass = True
    try:
        all_pass &= test_scenario_a_clean()
        all_pass &= test_scenario_b_arithmetic_error()
        all_pass &= test_scenario_c_missing_data()
        all_pass &= test_scenario_d_decision_logic()
        all_pass &= test_scenario_e_budget_overflow()
    except Exception as e:
        logger.error(f"[Test] FAILED with exception: {e}")
        import traceback
        traceback.print_exc()
        all_pass = False
    finally:
        _clean_db()

    print(f"\n{'='*55}")
    if all_pass:
        print("🎉 ALL PHASE 12 TESTS PASSED!")
    else:
        print("❌ SOME PHASE 12 TESTS FAILED")
    print(f"{'='*55}\n")
    sys.exit(0 if all_pass else 1)
