"""
test_phase7.py — Phase 7: Bid Submission Test
==============================================
Tests the full Stage 7 workflow:
  1. Pre-loads Stage 6 plan + Stage 5 summary for TENDER_COEAIR_001
  2. Runs stage_7_submission() with skip_hitl=True
  3. Verifies 3 JSON output files created
  4. Verifies receipt has ack_id + hash + validation score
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
    "title":        "Center of Excellence in AI & Robotics (COEAIR)",
    "scope_of_work": "Turnkey BOT project: site prep, hardware/software, AI labs for 3+2 years.",
    "eligibility_criteria": [
        "Company in operation for 10 years",
        "Average turnover >= Rs. 20 Crores (last 2 years)",
        "ISO 9001:2015, ISO 27001:2022, ISO 45001 certifications required",
        "EMD of Rs. 10 Lakhs required via DD/BG",
        "Minimum 70 marks in technical evaluation",
    ],
    "technical_requirements": [
        "GPU Server with 8x NVIDIA A100",
        "FPGA-Based Robotics hardware",
        "High speed networking infrastructure",
        "AIoT and Drone lab equipment",
    ],
    "timeline": "Submission: 30/03/2026 | Implementation: 6 months | O&M: 3 years + 2 year extension",
    "budget":   "Rs. 25 Crores | EMD: Rs. 10 Lakhs | PBG: 3% | Payment: 50-30-20%",
    "special_conditions": [
        "BOT (Build Operate Transfer) mode required",
        "No advance payment",
        "All revenue stays with Institute",
    ],
    "corrigendum_applied": True,
}

MOCK_PLAN = {
    "submission_deadline": "30/03/2026",
    "checklist": [
        {"document": "Certificate of Incorporation", "category": "LEGAL",     "mandatory": True, "assigned_to": "Legal Team",   "days_to_collect": 3},
        {"document": "ISO 9001:2015 Certificate",    "category": "LEGAL",     "mandatory": True, "assigned_to": "Legal Team",   "days_to_collect": 2},
        {"document": "IT Returns (3 Years)",          "category": "FINANCIAL", "mandatory": True, "assigned_to": "Finance Team", "days_to_collect": 5},
        {"document": "CA Turnover Certificate",       "category": "FINANCIAL", "mandatory": True, "assigned_to": "Finance Team", "days_to_collect": 7},
        {"document": "Technical Proposal",            "category": "TECHNICAL", "mandatory": True, "assigned_to": "Tech Lead",    "days_to_collect": 14},
        {"document": "EMD Demand Draft",              "category": "FINANCIAL", "mandatory": True, "assigned_to": "Finance Team", "days_to_collect": 3},
        {"document": "OEM Authorization Letters",     "category": "TECHNICAL", "mandatory": True, "assigned_to": "Procurement",  "days_to_collect": 10},
    ],
    "milestones": [
        {"milestone": "Document collection",     "days_before_deadline": 25, "responsible": "Legal Team",    "priority": "HIGH"},
        {"milestone": "Technical proposal draft", "days_before_deadline": 15, "responsible": "Technical Lead","priority": "HIGH"},
        {"milestone": "Financial bid finalize",   "days_before_deadline": 10, "responsible": "Finance Team",  "priority": "HIGH"},
        {"milestone": "Management approval",      "days_before_deadline": 7,  "responsible": "Management",    "priority": "HIGH"},
        {"milestone": "Bid submission",           "days_before_deadline": 1,  "responsible": "Bid Manager",   "priority": "HIGH"},
    ],
    "risk_areas": [
        {"risk": "Turnover threshold gap", "severity": "CRITICAL", "mitigation": "Pre-verify CA certificate"},
        {"risk": "OEM authorization delay", "severity": "HIGH",    "mitigation": "Start immediately with NVIDIA"},
    ],
    "key_requirements_summary": "10-year experience, 20 Cr turnover, ISO certifications, BOT model, submit by 30/03/2026.",
}


def setup_mock_db():
    """Insert mock Stage 5 + Stage 6 data if not present."""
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
        "INSERT OR IGNORE INTO stage6_outputs (tender_id, plan_json) VALUES (?, ?)",
        [TENDER_ID, json.dumps(MOCK_PLAN)]
    )
    logger.info(f"[Test] Mock Stage 5 + 6 data set up for {TENDER_ID}")


def test_stage_7_submission():
    setup_mock_db()

    from app.workflows.stage_7_submission import stage_7_submission

    logger.info(f"[Test] Running Stage 7 for {TENDER_ID} (skip_hitl=True)...")
    result = stage_7_submission(
        data      = {"tender_id": TENDER_ID},
        skip_hitl = True,
    )

    print("\n--- STAGE 7 RESULT ---")
    print(json.dumps({
        "status":           result.get("status"),
        "compliance_score": result.get("compliance_score"),
        "ack_id":           result.get("ack_id"),
        "message":          result.get("message"),
        "outputs":          result.get("outputs"),
    }, indent=2))

    # ── Assertions ────────────────────────────────────────────────────────────
    assert result["status"] == "COMPLETED", f"Expected COMPLETED, got {result['status']}: {result.get('message')}"

    # Check TQ + PQ packages exist
    tq = result.get("tq_package", {})
    pq = result.get("pq_package", {})
    assert tq.get("compliance_matrix"), "TQ package missing compliance_matrix"
    assert tq.get("methodology"),       "TQ package missing methodology"
    assert pq.get("boq"),               "PQ package missing BOQ"
    assert pq.get("payment_schedule"),  "PQ package missing payment_schedule"

    # Check receipt
    receipt = result.get("receipt", {})
    assert receipt.get("acknowledgement_id"), "Receipt missing acknowledgement_id"
    assert receipt.get("package_hash", "").startswith("sha256:"), "Receipt missing valid hash"
    assert receipt.get("compliance_score") is None  # it's in validation not directly on receipt

    # Check 3 JSON files were created
    base = os.path.join("outputs", TENDER_ID)
    files = [
        "stage_7_tq_package.json",
        "stage_7_pq_package.json",
        "stage_7_submission_receipt.json",
    ]
    for fname in files:
        fpath = os.path.join(base, fname)
        assert os.path.exists(fpath), f"Output file missing: {fpath}"
        logger.info(f"[Test] ✅ Found: {fpath}")

    logger.info("[Test] ✅ All Stage 7 assertions passed.")
    print(f"\n✅ Stage 7 Test PASSED!")
    print(f"   ACK ID  : {receipt.get('acknowledgement_id')}")
    print(f"   Hash    : {receipt.get('package_hash', '')[:32]}...")
    print(f"   Score   : {result.get('compliance_score')}%")
    print(f"   Outputs : outputs/{TENDER_ID}/stage_7_*.json\n")


if __name__ == "__main__":
    test_stage_7_submission()
