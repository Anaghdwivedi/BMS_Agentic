"""
Stage 13 — Final Output & Reporting
=====================================
Location: app/workflows/stage_13_report.py

Consolidates all evaluated data into professional reports.
- Aggregates decision narratives, scores, and guardrail checks.
- Runs ReportAgent to render HTML (and optionally PDF).
- Final HITL step for official award report approval.
- Storage in /outputs/{tender_id}/final_report/
"""
import os
import json
from datetime import datetime
from app.agents.report_agent import ReportAgent
from app.core.database import db
from app.core.constants import (
    STAGE_13, STATUS_COMPLETED, STATUS_FAILED,
    HITL_FINAL_REPORT
)
from app.core.logger import get_logger

logger = get_logger(__name__)


def stage_13_report(data: dict, skip_hitl: bool = False) -> dict:
    """
    Workflow for Phase 13 — Final Output & Reporting.
    
    Args:
        data (dict): tender_id (str)
        skip_hitl (bool): auto-approve final report
        
    Returns:
        dict: Stage status, report paths, and summary JSON.
    """
    tender_id = data.get("tender_id")
    if not tender_id:
        return {"status": STATUS_FAILED, "message": "Missing tender_id."}

    logger.info(f"[S13] Starting Final Reporting for {tender_id}")

    try:
        # 1. Fetch data from all relevant stages
        # ─────────────────────────────────────
        
        # Stage 1/5 Tender Summary
        row1 = db.fetch("SELECT summary_json FROM stage1_outputs WHERE tender_id = ?", tender_id)
        row5 = db.fetch("SELECT updated_summary_json FROM stage5_outputs WHERE tender_id = ?", tender_id)
        
        s5_summary = row5.get("updated_summary_json") if row5 else None
        s1_summary = row1.get("summary_json") if row1 else None
        tender_summary_json = s5_summary or s1_summary or "{}"
        tender_summary = json.loads(tender_summary_json) if tender_summary_json else {}

        # Stage 9 Technical
        row9 = db.fetch("SELECT score_json FROM stage9_outputs WHERE tender_id = ?", tender_id)
        stage_9_scorecard = json.loads(row9["score_json"]) if row9 and row9.get("score_json") else {}

        # Stage 10 Financial
        row10 = db.fetch("SELECT score_json FROM stage10_outputs WHERE tender_id = ?", tender_id)
        stage_10_scorecard = json.loads(row10["score_json"]) if row10 and row10.get("score_json") else {}

        # Stage 11 Decision
        row11 = db.fetch("SELECT report_json FROM stage11_outputs WHERE tender_id = ?", tender_id)
        stage_11_report = json.loads(row11["report_json"]) if row11 and row11.get("report_json") else {}

        # Stage 12 Reflection (Source of truth for validated scores)
        row12 = db.fetch("SELECT report_json FROM stage12_outputs WHERE tender_id = ?", tender_id)
        if not row12:
            return {
                "status": STATUS_FAILED,
                "message": f"Stage 12 (Reflection) not found for {tender_id}. Run Stage 12 first."
            }
        stage_12_validation_report = json.loads(row12["report_json"]) if row12.get("report_json") else {}

        # Aggregate context
        context = {
            "tender_summary": tender_summary,
            "stage_9_scorecard": stage_9_scorecard,
            "stage_10_scorecard": stage_10_scorecard,
            "stage_11_report": stage_11_report,
            "stage_12_validation_report": stage_12_validation_report,
            "audit_trail": _get_audit_trail(tender_id),
            "evaluation_method": "QCBS"
        }

        # 2. Invoke ReportAgent
        # ─────────────────────
        agent = ReportAgent()
        report_result = agent.generate_report(tender_id, context)

        if report_result["status"] == STATUS_FAILED:
            return {
                "status": STATUS_FAILED,
                "message": f"ReportAgent failed: {report_result['message']}"
            }

        report_html = report_result["report_html"]
        summary_json = report_result["summary_json"]

        # 3. Save Report Files
        # ────────────────────
        report_dir = f"outputs/{tender_id}/final_report/"
        os.makedirs(report_dir, exist_ok=True)
        
        html_filename = f"evaluation_report_{tender_id}.html"
        html_path = os.path.join(report_dir, html_filename)
        
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(report_html)
            
        json_filename = "report_summary.json"
        json_path = os.path.join(report_dir, json_filename)
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(summary_json, f, indent=2)

        # Optional PDF conversion
        pdf_filename = f"evaluation_report_{tender_id}.pdf"
        pdf_path = os.path.join(report_dir, pdf_filename)
        pdf_success = agent.convert_to_pdf(html_path, pdf_path)

        # 4. FINAL HITL Approval
        # ──────────────────────
        from app.cli.hitl_prompt import prompt_approval
        
        hitl_data = {
            "report_summary": summary_json,
            "html_report_path": html_path,
            "pdf_report_path": pdf_path if pdf_success else None,
            "award_decision": summary_json["award_decision"],
            "qcbs_score": summary_json["final_qcbs_score"]
        }
        
        decision = prompt_approval(
            task_type=HITL_FINAL_REPORT,
            tender_id=tender_id,
            data=hitl_data,
            skip_hitl=skip_hitl
        )

        if not decision["approved"]:
            logger.warning(f"[S13] Final Report REJECTED by {decision['reviewer_id']}")
            return {
                "status": STATUS_FAILED,
                "message": f"Final report rejected by {decision['reviewer_id']}: {decision.get('note', 'No note')}"
            }

        # 5. Persist to DB & Save Primary Result JSON
        # ──────────────────────────────────────────
        # Final consolidated JSON for the tender root
        root_json_path = f"outputs/{tender_id}/final_award_report.json"
        with open(root_json_path, "w", encoding="utf-8") as f:
            json.dump(summary_json, f, indent=2)

        db.execute(
            """INSERT OR REPLACE INTO stage13_outputs 
               (tender_id, report_path, summary_json, hitl_approved_at, hitl_approved_by)
               VALUES (?, ?, ?, CURRENT_TIMESTAMP, ?)""",
            [tender_id, root_json_path, json.dumps(summary_json), decision["reviewer_id"]]
        )
        db.save_json_output(tender_id, "stage_13_final_report", summary_json)

        logger.info(f"[S13] Final Reporting COMPLETED for {tender_id}")

        return {
            "stage_number": 13,
            "stage": STAGE_13,
            "status": STATUS_COMPLETED,
            "tender_id": tender_id,
            "report_path": root_json_path,
            "summary": summary_json,
            "message": f"Final evaluation result (JSON) approved and saved to: {root_json_path}"
        }

    except Exception as e:
        logger.error(f"[S13] Exception: {e}")
        return {"status": STATUS_FAILED, "message": f"Internal Stage 13 error: {str(e)}"}


def _get_audit_trail(tender_id: str) -> list:
    """Fetch all HITL decision points from the database history."""
    audit = []
    
    # ── Stage 1: TENDER INGESTION ─────────────────────────────────────────
    # Note: Stage 1 doesn't have a standardized hitl_approved_at column yet in its own table, 
    # but we can fetch it if it exists. For now, let's check common stages.
    
    stages = [
        ("stage1_outputs", "Stage 1: Tender Ingestion"),
        ("stage2_outputs", "Stage 2: Query Generation"),
        ("stage5_outputs", "Stage 5: Corrigendum Patching"),
        ("stage6_outputs", "Stage 6: Bid Planning"),
        ("stage7_outputs", "Stage 7: Bid Strategy/TQ"),
        ("stage8_outputs", "Stage 8: Eligibility Check"),
        ("stage9_outputs", "Stage 9: Technical Evaluation"),
        ("stage10_outputs", "Stage 10: Financial Evaluation"),
        ("stage11_outputs", "Stage 11: Final Award Decision"),
        ("stage12_outputs", "Stage 12: Rule-Based Reflection"),
    ]
    
    for table, label in stages:
        try:
            # Query the DB for the standard audit columns
            row = db.fetch(
                f"SELECT hitl_approved_at, hitl_approved_by, hitl_notes FROM {table} WHERE tender_id = ?",
                tender_id
            )
            if row and row.get("hitl_approved_at"):
                audit.append({
                    "stage": label,
                    "approved_by": row.get("hitl_approved_by") or "Unknown",
                    "approved_at": row.get("hitl_approved_at"),
                    "notes": row.get("hitl_notes") or "No notes provided."
                })
        except Exception:
            # Table might not exist or columns might be missing (ignore for now)
            continue
            
    return audit
