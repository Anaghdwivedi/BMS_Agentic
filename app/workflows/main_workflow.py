"""
Main Workflow Orchestrator
==========================
Location: app/workflows/main_workflow.py

Orchestrates the entire bid automation pipeline from Stage 1 to Stage 6.
Supports:
  - Sequential execution with real interactive HITL gates
  - Persistence-based resumption (loads previous stage data from DB)
  - skip_hitl flag to auto-approve all gates (for automated testing)
"""
import json
from app.core.logger import get_logger
from app.core.database import db
from app.core.constants import (
    STATUS_COMPLETED, STATUS_FAILED,
    STAGE_1, STAGE_2, STAGE_3, STAGE_4, STAGE_5, STAGE_6,
    STAGE_7, STAGE_8, STAGE_9, STAGE_10, STAGE_11, STAGE_12, STAGE_13,
)

# Import all stage entry points
from app.workflows.stage_1_tender      import stage_1_tender
from app.workflows.stage_2_query       import stage_2_query
from app.workflows.stage_3_meeting     import stage_3_meeting
from app.workflows.stage_4_post_query  import stage_4_post_query
from app.workflows.stage_5_corrigendum import stage_5_corrigendum
from app.workflows.stage_6_planning    import stage_6_planning
from app.workflows.stage_7_submission  import stage_7_submission
from app.workflows.stage_8_validation  import stage_8_validation
from app.workflows.stage_9_scoring     import stage_9_scoring
from app.workflows.stage_10_financial  import stage_10_financial
from app.workflows.stage_11_decision   import stage_11_decision
from app.workflows.stage_12_reflection import stage_12_reflection
from app.workflows.stage_13_report     import stage_13_report

logger = get_logger(__name__)


def run_main_workflow(data: dict, skip_hitl: bool = False) -> dict:
    """
    Primary Entry Point for the Pipeline.

    Args:
        data (dict):
            tender_id            (str): optional, used for resumption
            file_path            (str): path to initial PDF (Stage 1)
            company_profile_path (str): path to company profile PDF (Stage 1)
            transcript           (str): meeting transcript (Stage 3)
            corrigendum_pdf_path (str): amendment PDF (Stage 5)
            start_at             (int): resume from this stage (default 1)
        skip_hitl (bool): auto-approve all HITL gates (for --skip-hitl flag)

    Returns:
        dict: Final status and execution log.
    """
    tender_id     = data.get("tender_id")
    current_stage = data.get("start_at", 1)
    results       = {}
    data["skip_hitl"] = skip_hitl  # propagate to all stage functions that read from data

    from app.cli.display import show_banner, show_pipeline_summary, show_success, show_error

    logger.info("=" * 62)
    logger.info(f"🚀  BID AUTOMATION PIPELINE STARTING (Tender: {tender_id or 'NEW'})")
    logger.info("=" * 62)

    # ── STAGE 1: TENDER UNDERSTANDING ──────────────────────────────────────────
    if current_stage <= 1:
        if _stage_already_done("stage1_outputs", tender_id):
            logger.info(f"[Main] Stage 1 already completed for {tender_id} — loading from DB.")
            s1_extracted = db.fetch_stage1_summary(tender_id)
            data["tender_extracted"] = s1_extracted
            results[STAGE_1] = {
                "status": STATUS_COMPLETED,
                "output": {"tender_id": tender_id, "extracted": s1_extracted},
            }
        else:
            show_banner(1, STAGE_1, tender_id or "NEW")
            s1_result = stage_1_tender(data)
            results[STAGE_1] = s1_result
            if s1_result["status"] == STATUS_FAILED:
                show_error("Stage 1 failed.")
                return _pipeline_fail(results, "Stage 1 failed.")
            tender_id = s1_result["output"].get("tender_id")
            data["tender_id"]        = tender_id
            data["tender_extracted"] = s1_result["output"]["extracted"]

    # ── STAGE 2: QUERY GENERATION ──────────────────────────────────────────────
    if current_stage <= 2:
        show_banner(2, STAGE_2, tender_id)
        # Load Stage 1 from DB if resuming
        if STAGE_1 not in results:
            s1_data = db.fetch_stage1_summary(tender_id)
            if not s1_data:
                return _pipeline_fail(results, f"Stage 1 data missing for {tender_id}")
            data["tender_extracted"] = s1_data

        s2_result = stage_2_query(data, skip_hitl=skip_hitl)
        results[STAGE_2] = s2_result
        if s2_result["status"] == STATUS_FAILED:
            show_error("Stage 2 failed or queries rejected.")
            return _pipeline_fail(results, "Stage 2 failed.")

    # ── STAGE 3: PRE-BID MEETING ───────────────────────────────────────────────
    if current_stage <= 3:
        # Prompt the user for a meeting source (Fireflies / paste path / skip)
        # BEFORE deciding whether to run Stage 3. The prompt is defined inside
        # the Stage 3 workflow module.
        if not skip_hitl and not any([
            data.get("transcript"),
            data.get("meeting_id"),
            data.get("audio_path"),
        ]):
            from app.workflows.stage_3_meeting import _prompt_for_meeting_input
            data = _prompt_for_meeting_input(data)

        # Now decide: if the user still has no transcript/meeting_id, skip.
        if not data.get("transcript") and not data.get("meeting_id"):
            logger.warning("[Main] Skipping Stage 3: user chose to skip.")
        else:
            show_banner(3, STAGE_3, tender_id)
            s3_result = stage_3_meeting(data, skip_hitl=skip_hitl)
            results[STAGE_3] = s3_result
            if s3_result["status"] == STATUS_FAILED:
                show_error("Stage 3 failed or meeting review rejected.")
                return _pipeline_fail(results, "Stage 3 failed.")
            data["stage_3"] = s3_result.get("output", {})

    # ── STAGE 4: POST-MEETING QUERY REFINEMENT ─────────────────────────────────
    if current_stage <= 4:
        if STAGE_3 not in results and not data.get("stage_3"):
            logger.info("[Main] Skipping Stage 4: Stage 3 was skipped.")
        else:
            show_banner(4, STAGE_4, tender_id)
            s4_result = stage_4_post_query(data, skip_hitl=skip_hitl)
            results[STAGE_4] = s4_result
            if s4_result["status"] == STATUS_FAILED:
                show_error("Stage 4 failed or refined queries rejected.")
                return _pipeline_fail(results, "Stage 4 failed.")

    # ── STAGE 5: CORRIGENDUM TRACKING ──────────────────────────────────────────
    if current_stage <= 5:
        # If caller hasn't supplied a corrigendum path, ask the user
        # interactively (unless --skip-hitl is set). The prompt offers to
        # auto-generate a corrigendum from the Stage 3 meeting insights.
        if not data.get("corrigendum_pdf_path") and not skip_hitl:
            data["corrigendum_pdf_path"] = _prompt_for_corrigendum_path(
                tender_id    = tender_id,
                stage3_result = results.get(STAGE_3) or {},
                stage1_result = results.get(STAGE_1) or {},
            )

        if not data.get("corrigendum_pdf_path"):
            logger.info("[Main] Skipping Stage 5: No corrigendum path provided.")
        else:
            show_banner(5, STAGE_5, tender_id)
            s5_result = stage_5_corrigendum(data, skip_hitl=skip_hitl)
            results[STAGE_5] = s5_result
            if s5_result["status"] == STATUS_FAILED:
                show_error("Stage 5 failed or corrigendum rejected.")
                return _pipeline_fail(results, "Stage 5 failed.")

    # ── STAGE 6: BID PREPARATION PLANNING ─────────────────────────────────────
    if current_stage <= 6:
        show_banner(6, STAGE_6, tender_id)
        s6_result = stage_6_planning(data, skip_hitl=skip_hitl)
        results[STAGE_6] = s6_result
        if s6_result["status"] == STATUS_FAILED:
            show_error("Stage 6 failed or bid plan rejected.")
            return _pipeline_fail(results, "Stage 6 failed.")

    # ── STAGE 7: BID DOCUMENT DRAFTING & SUBMISSION ────────────────────────────
    if current_stage <= 7:
        show_banner(7, STAGE_7, tender_id)
        s7_result = stage_7_submission(data, skip_hitl=skip_hitl)
        results[STAGE_7] = s7_result
        if s7_result["status"] == STATUS_FAILED:
            show_error("Stage 7 failed or bid packages rejected.")
            return _pipeline_fail(results, "Stage 7 failed.")

    # ── STAGE 8: ELIGIBILITY VALIDATION ───────────────────────────────────────
    if current_stage <= 8:
        show_banner(8, STAGE_8, tender_id)
        s8_result = stage_8_validation(data, skip_hitl=skip_hitl)
        results[STAGE_8] = s8_result
        if s8_result["status"] == STATUS_FAILED:
            show_error("Stage 8 failed — eligibility rejected or validation error.")
            return _pipeline_fail(results, "Stage 8 failed.")

    # ── STAGE 9: TECHNICAL EVALUATION (QCBS) ──────────────────────────────────
    if current_stage <= 9:
        show_banner(9, STAGE_9, tender_id)
        s9_result = stage_9_scoring(data, skip_hitl=skip_hitl)
        results[STAGE_9] = s9_result
        if s9_result["status"] == STATUS_FAILED:
            show_error("Stage 9 failed — scoring error or score rejected.")
            return _pipeline_fail(results, "Stage 9 failed.")

    # ── STAGE 10: FINANCIAL EVALUATION (QCBS) ─────────────────────────────────
    if current_stage <= 10:
        show_banner(10, STAGE_10, tender_id)
        s10_result = stage_10_financial(data, skip_hitl=skip_hitl)
        results[STAGE_10] = s10_result
        if s10_result["status"] == STATUS_FAILED:
            show_error("Stage 10 failed — financial evaluation error or rejected.")
            return _pipeline_fail(results, "Stage 10 failed.")

    # ── STAGE 11: DECISION ENGINE ─────────────────────────────────────────────
    if current_stage <= 11:
        show_banner(11, STAGE_11, tender_id)
        s11_result = stage_11_decision(data, skip_hitl=skip_hitl)
        results[STAGE_11] = s11_result
        if s11_result["status"] == STATUS_FAILED:
            show_error("Stage 11 failed — decision rejected or error.")
            return _pipeline_fail(results, "Stage 11 failed.")

    # ── STAGE 12: REFLECTION & GUARDRAILS ─────────────────────────────────────
    if current_stage <= 12:
        show_banner(12, STAGE_12, tender_id)
        s12_result = stage_12_reflection(data, skip_hitl=skip_hitl)
        results[STAGE_12] = s12_result
        if s12_result["status"] == STATUS_FAILED:
            show_error("Stage 12 failed — validation rejected or critical errors.")
            return _pipeline_fail(results, "Stage 12 failed.")

    # ── STAGE 13: FINAL OUTPUT & REPORTING ────────────────────────────────────
    if current_stage <= 13:
        show_banner(13, STAGE_13, tender_id)
        s13_result = stage_13_report(data, skip_hitl=skip_hitl)
        results[STAGE_13] = s13_result
        if s13_result["status"] == STATUS_FAILED:
            show_error("Stage 13 failed — report rejected or error.")
            return _pipeline_fail(results, "Stage 13 failed.")

    logger.info("=" * 62)
    logger.info(f"✅  PIPELINE COMPLETED (Tender: {tender_id})")
    logger.info("=" * 62)

    show_pipeline_summary(results)
    show_success(f"Pipeline complete! Final report: {results.get(STAGE_13, {}).get('report_path', 'N/A')}")

    return {
        "status":    STATUS_COMPLETED,
        "tender_id": tender_id,
        "results":   results,
        "message":   "Pipeline executed successfully through Phase 13.",
    }


def _stage_already_done(table: str, tender_id: str) -> bool:
    """Return True when a stage row already exists in the DB for this tender."""
    return bool(tender_id) and db.stage_exists(table, tender_id)


def _pipeline_fail(results: dict, message: str) -> dict:
    logger.error(f"❌ PIPELINE ABORTED: {message}")
    return {
        "status":  STATUS_FAILED,
        "results": results,
        "message": message,
    }


def _prompt_for_corrigendum_path(
    tender_id: str,
    stage3_result: dict,
    stage1_result: dict,
) -> str:
    """
    Interactive HITL gate: choose how to provide the Stage 5 corrigendum.

    Options:
      [P]aste an existing corrigendum file path (government-issued or your own)
      [G]enerate one automatically from Stage 3 meeting insights
      [S]kip Stage 5 entirely (press Enter)

    The auto-generated corrigendum is saved to:
        input/corrigendum/<tender_id>_auto_corrigendum.txt
    """
    import os

    print("\n" + "=" * 62)
    print("  STAGE 5: CORRIGENDUM (optional)")
    print("=" * 62)
    print("  [P] Paste a file path to an existing corrigendum (.txt or .pdf)")
    print("  [G] Generate a corrigendum automatically from meeting insights")
    print("  [S] Skip Stage 5 (press Enter)")
    print("-" * 62)

    choice = input("  Your choice [P/G/S] (default S): ").strip().upper()

    if choice == "P":
        path = input("  Corrigendum path: ").strip().strip('"').strip("'")
        if not path:
            return ""
        if not os.path.exists(path):
            logger.warning(f"[Main] Corrigendum path not found: {path}. Skipping Stage 5.")
            return ""
        return path

    if choice == "G":
        # Try the in-memory result first (fresh run); fall back to SQLite
        # (resume-from-N invocations where earlier stages ran previously).
        meeting_analysis = _extract_meeting_analysis(stage3_result)
        if not meeting_analysis and tender_id:
            meeting_analysis = _load_meeting_analysis_from_db(tender_id)

        if not meeting_analysis:
            print("  No meeting analysis available — cannot auto-generate corrigendum.")
            print("  Run Stage 3 first (pick a Fireflies meeting or paste a transcript).")
            logger.warning("[Main] No Stage 3 meeting analysis in results OR DB; skipping auto-generation.")
            return ""

        tender_summary = _extract_tender_summary(stage1_result)
        if not tender_summary and tender_id:
            tender_summary = _load_tender_summary_from_db(tender_id)

        from app.services.corrigendum_drafter import draft_corrigendum_from_meeting

        generated_path = draft_corrigendum_from_meeting(
            tender_id        = tender_id,
            tender_summary   = tender_summary,
            meeting_analysis = meeting_analysis,
        )
        if not generated_path:
            print("  Auto-generation failed — skipping Stage 5.")
            return ""

        print(f"  ✔ Generated corrigendum saved to: {generated_path}")
        return generated_path

    return ""


def _extract_meeting_analysis(stage3_result: dict) -> dict:
    """Unwrap Stage 3's meeting_analyzer output from the workflow result."""
    if not stage3_result:
        return {}
    output = stage3_result.get("output") or {}
    return output.get("analysis") or output.get("meeting_analysis") or {}


def _load_meeting_analysis_from_db(tender_id: str) -> dict:
    """
    Fall-back for resumed runs: read Stage 3's meeting analysis directly
    from SQLite so auto-corrigendum still works when the in-memory results
    dict is empty.
    """
    try:
        row = db.fetch_stage3_summary(tender_id)
    except Exception as e:
        logger.warning(f"[Main] Could not load Stage 3 from DB: {e}")
        return {}
    if not row:
        return {}
    # fetch_stage3_summary may return either a dict or an already-unwrapped
    # analysis object depending on the version of the DB layer.
    return row.get("analysis") or row.get("meeting_analysis") or row


def _load_tender_summary_from_db(tender_id: str) -> dict:
    """Fall-back for resumed runs: read Stage 1 summary from SQLite."""
    try:
        row = db.fetch_stage1_summary(tender_id)
    except Exception as e:
        logger.warning(f"[Main] Could not load Stage 1 from DB: {e}")
        return {}
    return row or {}


def _extract_tender_summary(stage1_result: dict) -> dict:
    """Unwrap Stage 1's extracted tender summary from the workflow result."""
    if not stage1_result:
        return {}
    output = stage1_result.get("output") or {}
    return (
        output.get("extracted")
        or output.get("summary")
        or output.get("tender_summary")
        or {}
    )
