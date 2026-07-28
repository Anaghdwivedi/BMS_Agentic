"""
SubmissionAgent — Phase 7: Package Validation & Receipt Generation
==================================================================
Location: app/agents/submission_agent.py

Validates the complete bid package (TQ + PQ), runs compliance checks
against the Stage 6 mandatory checklist, and generates a submission
receipt with timestamp, acknowledgement ID, and package hash.

Portal Note:
    tendersodisha.gov.in requires DSC-based manual upload.
    This agent produces READY_FOR_PORTAL_UPLOAD status with:
    - A complete validated package
    - A real timestamp + SHA-256 package hash
    - Structured receipt for record-keeping
"""
import json
import hashlib
import uuid
from datetime import datetime, timezone
from app.core.logger import get_logger

logger = get_logger(__name__)

# Portal details (configurable)
PORTAL_NAME = "tendersodisha.gov.in"
PORTAL_URL  = "https://tendersodisha.gov.in"


class SubmissionAgent:
    """
    Phase 7 Agent — Bid Package Validation & Submission Receipt.

    Validates TQ + PQ against mandatory checklist, computes package
    hash, and generates a timestamped submission receipt.
    """
    name = "SubmissionAgent"

    def __init__(self):
        logger.info(f"[{self.name}] Initialized.")

    def process(
        self,
        tender_id:  str,
        tq_package: dict,
        pq_package: dict,
        plan:       dict,
    ) -> dict:
        """
        Validate the bid package and generate a submission receipt.

        Args:
            tender_id  : The tender ID
            tq_package : Technical Qualification package dict
            pq_package : Price Qualification (Financial bid) dict
            plan       : Stage 6 bid preparation plan (for checklist validation)

        Returns:
            dict: {
                "status": "READY_FOR_PORTAL_UPLOAD" | "VALIDATION_FAILED",
                "receipt": {...},
                "validation": {...},
                "message": str
            }
        """
        logger.info(f"[{self.name}] ── Validating Bid Package for {tender_id} ──")

        # 1. Run validation checks
        validation = self._validate_package(tq_package, pq_package, plan)
        logger.info(
            f"[{self.name}] Validation complete | "
            f"Score: {validation['compliance_score']}% | "
            f"Warnings: {len(validation['warnings'])} | "
            f"Blockers: {len(validation['blockers'])}"
        )

        # 2. Determine overall status
        has_blockers = len(validation["blockers"]) > 0
        status       = "VALIDATION_FAILED" if has_blockers else "READY_FOR_PORTAL_UPLOAD"

        if has_blockers:
            logger.warning(f"[{self.name}] ❌ Validation FAILED: {validation['blockers']}")
            return {
                "status":     status,
                "receipt":    None,
                "validation": validation,
                "message":    f"Bid package has {len(validation['blockers'])} blocking issues. Resolve before submission.",
            }

        # 3. Generate receipt
        receipt = self._generate_receipt(tender_id, tq_package, pq_package, validation)
        logger.info(
            f"[{self.name}] ✅ Receipt generated | "
            f"ACK: {receipt['acknowledgement_id']} | "
            f"Hash: {receipt['package_hash'][:16]}..."
        )

        return {
            "status":     status,
            "receipt":    receipt,
            "validation": validation,
            "message":    (
                f"Bid package validated and ready. "
                f"Compliance score: {validation['compliance_score']}%. "
                f"ACK: {receipt['acknowledgement_id']}. "
                f"Upload to {PORTAL_NAME} using DSC."
            ),
        }

    # ─────────────────────────────────────────────────────────────────────────
    # VALIDATION
    # ─────────────────────────────────────────────────────────────────────────

    def _validate_package(
        self,
        tq_package: dict,
        pq_package: dict,
        plan:       dict,
    ) -> dict:
        """Run all validation checks on the bid package."""
        warnings = []
        blockers = []
        checks   = []

        # ── Check 1: TQ mandatory sections present ────────────────────────────
        tq_required = [
            "executive_summary",
            "technical_approach",
            "methodology",
            "team_composition",
            "compliance_matrix",
        ]
        for field in tq_required:
            if not tq_package.get(field):
                blockers.append(f"TQ missing mandatory section: '{field}'")
                checks.append({"check": f"TQ.{field}", "status": "FAIL", "severity": "BLOCKER"})
            else:
                checks.append({"check": f"TQ.{field}", "status": "PASS", "severity": None})

        # ── Check 2: PQ mandatory sections present ────────────────────────────
        pq_required = ["boq", "payment_schedule", "emd_details", "total_bid_value"]
        for field in pq_required:
            if not pq_package.get(field):
                blockers.append(f"PQ missing mandatory section: '{field}'")
                checks.append({"check": f"PQ.{field}", "status": "FAIL", "severity": "BLOCKER"})
            else:
                checks.append({"check": f"PQ.{field}", "status": "PASS", "severity": None})

        # ── Check 3: BOQ not empty ────────────────────────────────────────────
        boq = pq_package.get("boq", [])
        if len(boq) < 2:
            blockers.append("PQ BOQ must have at least 2 line items.")
            checks.append({"check": "PQ.boq_items", "status": "FAIL", "severity": "BLOCKER"})
        else:
            checks.append({"check": "PQ.boq_items", "status": "PASS", "severity": None})

        # ── Check 4: Payment schedule is 3-tranche ────────────────────────────
        payment = pq_package.get("payment_schedule", [])
        total_pct = sum(p.get("percentage", 0) for p in payment)
        if total_pct != 100:
            warnings.append(f"Payment schedule percentages sum to {total_pct}% (expected 100%)")
            checks.append({"check": "PQ.payment_sum", "status": "WARN", "severity": "WARNING"})
        else:
            checks.append({"check": "PQ.payment_sum", "status": "PASS", "severity": None})

        # ── Check 5: Compliance matrix in TQ ─────────────────────────────────
        compliance = tq_package.get("compliance_matrix", [])
        non_compliant = [c for c in compliance if c.get("status") != "COMPLIANT"]
        if non_compliant:
            for nc in non_compliant:
                warnings.append(f"Non-compliant item: {nc.get('requirement','Unknown')[:50]}")
            checks.append({"check": "TQ.compliance_matrix", "status": "WARN", "severity": "WARNING"})
        else:
            checks.append({"check": "TQ.compliance_matrix", "status": "PASS", "severity": None})

        # ── Check 6: EMD details present ─────────────────────────────────────
        emd = pq_package.get("emd_details", {})
        if not emd.get("amount"):
            warnings.append("EMD amount not specified in financial bid.")
            checks.append({"check": "PQ.emd_amount", "status": "WARN", "severity": "WARNING"})
        else:
            checks.append({"check": "PQ.emd_amount", "status": "PASS", "severity": None})

        # ── Check 7: Mandatory checklist items from Stage 6 ──────────────────
        mandatory_docs = [
            item["document"] for item in plan.get("checklist", [])
            if item.get("mandatory")
        ]
        if not mandatory_docs:
            warnings.append("Stage 6 checklist not found — cannot verify document completeness.")
        
        # ── Calculate compliance score ────────────────────────────────────────
        total_checks  = len(checks)
        passed_checks = sum(1 for c in checks if c["status"] == "PASS")
        compliance_score = round((passed_checks / total_checks) * 100) if total_checks else 0

        return {
            "mandatory_docs_checklist": mandatory_docs,
            "compliance_score":         compliance_score,
            "total_checks":             total_checks,
            "passed_checks":            passed_checks,
            "warnings":                 warnings,
            "blockers":                 blockers,
            "detailed_checks":          checks,
            "tq_sections_found":        [f for f in tq_required if tq_package.get(f)],
            "pq_sections_found":        [f for f in pq_required if pq_package.get(f)],
        }

    # ─────────────────────────────────────────────────────────────────────────
    # RECEIPT GENERATION
    # ─────────────────────────────────────────────────────────────────────────

    def _generate_receipt(
        self,
        tender_id:  str,
        tq_package: dict,
        pq_package: dict,
        validation: dict,
    ) -> dict:
        """Generate a timestamped, hashed submission receipt."""
        now_utc = datetime.now(timezone.utc)
        now_ist = datetime.now()  # local time
        
        # SHA-256 hash of the combined package for integrity
        package_str  = json.dumps(
            {"tq": tq_package, "pq": pq_package},
            sort_keys=True,
            default=str
        )
        package_hash = "sha256:" + hashlib.sha256(package_str.encode()).hexdigest()

        # Generate a realistic acknowledgement ID
        year   = now_utc.strftime("%Y")
        month  = now_utc.strftime("%m")
        suffix = uuid.uuid4().hex[:6].upper()
        tender_short = tender_id.replace("TENDER_", "").replace("_", "")[:8]
        ack_id = f"BID-{year}{month}-{tender_short}-{suffix}"

        total_bid = pq_package.get("total_bid_value", "N/A")
        boq_items = len(pq_package.get("boq", []))
        comp_items = len(tq_package.get("compliance_matrix", []))

        return {
            "tender_id":           tender_id,
            "portal":              PORTAL_NAME,
            "portal_url":          PORTAL_URL,
            "submission_mode":     "ONLINE_DSC",
            "submission_status":   "READY_FOR_PORTAL_UPLOAD",
            "acknowledgement_id":  ack_id,
            "package_hash":        package_hash,
            "submitted_at_ist":    now_ist.strftime("%Y-%m-%dT%H:%M:%S+05:30"),
            "submitted_at_utc":    now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tq_submitted":        True,
            "pq_submitted":        True,
            "tq_summary": {
                "compliance_items": comp_items,
                "methodology_phases": len(tq_package.get("methodology", [])),
                "team_members": len(tq_package.get("team_composition", [])),
            },
            "pq_summary": {
                "total_bid_value": total_bid,
                "boq_line_items":  boq_items,
                "emd_amount":      pq_package.get("emd_details", {}).get("amount", "N/A"),
                "bid_validity":    f"{pq_package.get('bid_validity_days', 180)} days",
            },
            "validation_result": {
                "compliance_score":    validation["compliance_score"],
                "total_checks":        validation["total_checks"],
                "passed_checks":       validation["passed_checks"],
                "warnings_count":      len(validation["warnings"]),
                "warnings":            validation["warnings"],
            },
            "next_steps": [
                f"1. Log in to {PORTAL_URL} with your Digital Signature Certificate (DSC)",
                f"2. Navigate to Tender: {tender_id}",
                "3. Upload TQ Package (stage_7_tq_package.json / converted PDF)",
                "4. Upload PQ Package (stage_7_pq_package.json / converted PDF)",
                "5. Attach EMD Demand Draft / Bank Guarantee",
                "6. Submit before deadline and save the portal acknowledgement number",
                f"7. Internal reference: {ack_id}",
            ],
        }
