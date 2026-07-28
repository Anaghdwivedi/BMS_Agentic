"""
test_phase9.py — Phase 9: Technical Evaluation (QCBS Scoring) Test
====================================================================
Tests:
  1. ScoringAgent returns 5 dimension scores with justifications
  2. Quality score is within valid range (0-100)
  3. QCBS quality contribution = quality_score × 0.70
  4. Grade computed correctly
  5. HITL decision stamped in JSON
  6. Output file stage_9_technical_score.json created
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

MOCK_SUMMARY = {
    "title": "Center of Excellence in AI & Robotics (COEAIR)",
    "scope_of_work": "Turnkey BOT project for AI/Robotics CoE setup and 3+2 year O&M.",
    "eligibility_criteria": [
        "Company in operation for 10 years",
        "Average annual turnover >= Rs. 20 Crores (last 2 years)",
        "ISO 9001:2015, ISO 27001:2022, ISO 45001 certifications",
        "EMD of Rs. 10 Lakhs via DD/BG",
    ],
    "technical_requirements": [
        "GPU Server with 8x NVIDIA A100 80GB",
        "FPGA-based Robotics hardware",
        "High-speed networking (100 Gbps)",
        "AIoT and Drone lab equipment",
    ],
    "budget": "Rs. 25 Crores",
    "special_conditions": ["BOT model", "No advance payment", "Revenue stays with Institute"],
    "corrigendum_applied": True,
}

MOCK_TQ = {
    "executive_summary": (
        "Ooumph AI Limited, established 2012 (12+ years), brings unmatched AI/Robotics CoE "
        "expertise. We have deployed 3 government AI CoEs, including IIT Delhi (Rs. 22 Cr, 2022) "
        "and DRDO Robotics Lab (Rs. 18 Cr, 2021). Our team of 45 experts includes 8 PhD-level "
        "AI researchers and 12 Robotics engineers. We fully accept and understand the BOT model."
    ),
    "understanding_of_requirements": (
        "We have thoroughly reviewed the tender including all corrigendum amendments. "
        "We understand this is a BOT model engagement where all revenue remains with the Institute. "
        "The 12-month delivery timeline and 3+2 year O&M commitment are accepted. "
        "Our GPU infrastructure (8x NVIDIA A100 80GB per corrigendum amendment) is pre-sourced."
    ),
    "technical_approach": (
        "End-to-end turnkey delivery: Phase 1 site prep (Month 1-2), Phase 2 hardware deployment "
        "(Month 2-4), Phase 3 AI lab setup (Month 4-8), Phase 4 training & commissioning "
        "(Month 8-12). All infrastructure spec matching A100 GPU clusters with 100Gbps networking."
    ),
    "methodology": [
        {"phase": "Site Preparation",      "duration": "2 months",  "activities": ["Civil works", "Power & cooling"],   "deliverables": ["Site readiness report"]},
        {"phase": "Hardware Deployment",   "duration": "2 months",  "activities": ["GPU install", "Network setup"],     "deliverables": ["Hardware commissioning"]},
        {"phase": "AI Lab Setup",          "duration": "4 months",  "activities": ["Software install", "Lab config"],   "deliverables": ["AI lab operational"]},
        {"phase": "Training & Handover",   "duration": "4 months",  "activities": ["Staff training", "Documentation"],  "deliverables": ["Acceptance certificate"]},
    ],
    "team_composition": [
        {"role": "Project Director",  "qualifications": "PhD CS, PMP, 15 yrs",    "responsibility": "Overall delivery & governance"},
        {"role": "AI Tech Lead",      "qualifications": "PhD AI/ML, 10 yrs",       "responsibility": "AI curriculum & lab design"},
        {"role": "Robotics Engineer", "qualifications": "M.Tech Robotics, 8 yrs",  "responsibility": "FPGA & robotics hardware"},
        {"role": "Infra Architect",   "qualifications": "NVIDIA certified, 12 yrs","responsibility": "GPU & network infrastructure"},
        {"role": "O&M Manager",       "qualifications": "PMP, ITIL, 10 yrs",       "responsibility": "3-year operations management"},
    ],
    "past_project_references": [
        {"project": "IIT Delhi AI CoE",    "client": "IIT Delhi",  "value": "Rs. 22 Crores", "year": "2022", "relevance": "Identical AI CoE BOT setup"},
        {"project": "DRDO Robotics Lab",   "client": "DRDO",       "value": "Rs. 18 Crores", "year": "2021", "relevance": "FPGA + GPU Robotics lab"},
        {"project": "NIT Warangal AI Lab", "client": "NIT Warangal","value": "Rs. 12 Crores", "year": "2020", "relevance": "AI/ML curriculum + infrastructure"},
    ],
    "compliance_matrix": [
        {"requirement": "10 years operation",           "our_response": "Established 2012, 12+ years",        "status": "COMPLIANT"},
        {"requirement": "Turnover >= Rs. 20 Cr",        "our_response": "Rs. 25 Cr average (FY23-24)",        "status": "COMPLIANT"},
        {"requirement": "ISO 9001:2015",                "our_response": "Cert QMS-2024-001 valid till 2027",  "status": "COMPLIANT"},
        {"requirement": "BOT model acceptance",         "our_response": "Fully accepted per clause 7",        "status": "COMPLIANT"},
        {"requirement": "EMD Rs. 10 Lakhs",             "our_response": "DD enclosed from SBI",              "status": "COMPLIANT"},
    ],
    "unique_value_proposition": (
        "Only bidder with 3 completed government AI CoEs, pre-certified NVIDIA GPU supply chain, "
        "and in-house trained faculty available for institutional knowledge transfer."
    ),
    "risk_mitigation_plan": [
        {"risk": "GPU supply delay",        "mitigation": "Pre-ordered 30-day buffer stock from NVIDIA India"},
        {"risk": "Skilled manpower",        "mitigation": "Internal pool of 45 certified AI/Robotics experts"},
        {"risk": "Timeline overrun",        "mitigation": "Agile milestones with bi-weekly review gates"},
        {"risk": "BOT revenue uncertainty", "mitigation": "Conservative BOT projections with break-even analysis"},
    ],
}


def setup_db():
    from app.core.database import db
    db.execute(
        "INSERT OR IGNORE INTO stage1_outputs (tender_id, summary_json) VALUES (?, ?)",
        [TENDER_ID, json.dumps(MOCK_SUMMARY)]
    )
    db.execute(
        "INSERT OR IGNORE INTO stage5_outputs (tender_id, changes_json, updated_summary_json) VALUES (?, ?, ?)",
        [TENDER_ID, json.dumps([]), json.dumps(MOCK_SUMMARY)]
    )
    db.execute(
        """INSERT OR REPLACE INTO stage7_outputs
           (tender_id, tq_json, pq_json, receipt_json, submitted_at)
           VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)""",
        [TENDER_ID, json.dumps(MOCK_TQ), json.dumps({"boq": [], "total_bid_value": "Rs. 24.85 Crores"}), json.dumps({})]
    )
    db.execute(
        """INSERT OR IGNORE INTO stage8_outputs
           (tender_id, report_json, eligibility_status, eligibility_score)
           VALUES (?, ?, ?, ?)""",
        [TENDER_ID, json.dumps({}), "ELIGIBLE", 100]
    )
    logger.info(f"[Test] DB setup complete for {TENDER_ID}")


def test_stage_9_scoring():
    setup_db()
    from app.workflows.stage_9_scoring import stage_9_scoring

    logger.info("[Test] Running Stage 9 (skip_hitl=True)...")
    result = stage_9_scoring(
        data      = {"tender_id": TENDER_ID},
        skip_hitl = True,
    )

    print("\n--- STAGE 9 RESULT ---")
    print(json.dumps({
        "status":                    result.get("status"),
        "quality_score":             result.get("quality_score"),
        "qcbs_quality_contribution": result.get("qcbs_quality_contribution"),
        "grade":                     result.get("grade"),
        "message":                   result.get("message"),
    }, indent=2))

    # Assertions
    assert result["status"] == "COMPLETED", f"Expected COMPLETED: {result.get('message')}"

    quality_score             = result["quality_score"]
    qcbs_quality_contribution = result["qcbs_quality_contribution"]
    grade                     = result["grade"]

    assert 0 <= quality_score <= 100,    f"Quality score out of range: {quality_score}"
    assert grade in ("A", "B", "C", "D"), f"Invalid grade: {grade}"
    assert abs(qcbs_quality_contribution - round(quality_score * 0.70, 2)) < 0.1, \
        f"QCBS contribution mismatch: expected {round(quality_score * 0.70, 2)}, got {qcbs_quality_contribution}"

    # Check 5 dimensions
    scorecard = result["scorecard"]
    dims = scorecard.get("dimension_scores", [])
    assert len(dims) == 5, f"Expected 5 dimensions, got {len(dims)}"

    for dim in dims:
        assert "awarded_score" in dim,  f"Missing awarded_score in: {dim}"
        assert "justification" in dim,  f"Missing justification in: {dim}"
        assert dim["awarded_score"] <= dim["max_score"], \
            f"Score {dim['awarded_score']} exceeds max {dim['max_score']} for {dim['id']}"

    # Check HITL decision stamped
    assert scorecard.get("hitl_decision") == "APPROVED", "HITL decision not stamped"

    # Check output file
    json_path = os.path.join("outputs", TENDER_ID, "stage_9_technical_score.json")
    assert os.path.exists(json_path), f"Output file missing: {json_path}"

    with open(json_path, "r", encoding="utf-8") as f:
        saved = json.load(f)
    assert "dimension_scores"          in saved
    assert "qcbs_quality_contribution" in saved

    logger.info(f"[Test] ✅ All Stage 9 assertions passed.")

    print(f"\n✅ Stage 9 Test PASSED!")
    print(f"   Quality Score  : {quality_score}/100")
    print(f"   QCBS (×0.70)   : {qcbs_quality_contribution}/70")
    print(f"   Grade          : {grade}")
    print(f"   Dimensions     : {len(dims)}")

    # Print dimension breakdown
    print(f"\n   {'Dimension':<40} {'Score':>6} {'Max':>4} {'%':>6}")
    print(f"   {'─'*58}")
    for d in dims:
        print(f"   {d['name']:<40} {d['awarded_score']:>6.1f} {d['max_score']:>4} {d['percentage']:>5.1f}%")
    print(f"   {'─'*58}")
    print(f"   {'TOTAL':<40} {quality_score:>6.1f} {'100':>4}")
    print(f"\n   Report: {json_path}\n")


if __name__ == "__main__":
    test_stage_9_scoring()
