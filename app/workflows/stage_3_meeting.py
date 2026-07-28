"""
Stage 3 — Pre-Bid Meeting Analysis (Enhanced)
=============================================
Location: app/workflows/stage_3_meeting.py

Orchestrates the MeetingAgent to analyse a pre-bid meeting transcript,
resolve open queries, and surface new insights.

Supports:
1. Automated fetching via Fireflies meeting_id
2. Manual transcript review
3. Audio fallback
"""
import json
from app.agents.meeting_agent import MeetingAgent
from app.core.constants import (
    STAGE_3, STATUS_COMPLETED, STATUS_FAILED, HITL_MEETING_REVIEW
)
from app.core.logger import get_logger
from app.core.database import db

logger = get_logger(__name__)


def stage_3_meeting(data: dict, skip_hitl: bool = False) -> dict:
    """
    Stage 3 — ACTIVE (Enhanced API Version)

    Input:
        data["meeting_id"]  → Fireflies meeting ID (Preferred)
        data["transcript"]  → Text (Fallback)
        data["audio_path"]  → Audio file (Fallback)
        data["tender_id"]   → Tender identifier
        skip_hitl           → Auto-approve HITL (testing only)
    """
    logger.info("=" * 55)
    logger.info(f"[S3] Starting: {STAGE_3}")
    logger.info("=" * 55)

    tender_id = data.get("tender_id", "unknown")

    try:
        # ── Step 1: Initialize Agent ─────────────────────────────────────────
        # Meeting source selection happens in main_workflow.py BEFORE calling
        # this stage (so the user's F/P/S choice determines whether Stage 3
        # runs at all). By the time we get here, data["transcript"] or
        # data["meeting_id"] is guaranteed to be set.
        agent  = MeetingAgent()

        # ── Step 2: Process Meeting ──────────────────────────────────────────
        result = agent.process(data)

        if result["status"] == STATUS_FAILED:
            logger.error(f"[S3] Failed: {result['message']}")
            return {
                "stage_number":  3,
                "stage":         STAGE_3,
                "agent":         "MeetingAgent",
                "status":        STATUS_FAILED,
                "output":        None,
                "hitl_required": False,
                "message":       result["message"],
            }

        analysis = result.get("analysis", {})
        logger.info(
            f"[S3] ✅ Done | "
            f"Resolved={len(analysis.get('resolved_queries',[]))} | "
            f"Unresolved Issues={len(analysis.get('unresolved_issues',[]))} | "
            f"New Queries={len(analysis.get('new_queries',[]))}"
        )

        # ── Step 3: Persistence ──────────────────────────────────────────────
        db.execute(
            "INSERT OR REPLACE INTO stage3_outputs (tender_id, output_json) VALUES (?, ?)",
            [tender_id, json.dumps(result)]
        )
        db.save_json_output(tender_id, "stage_3_meeting_insights", result)
        logger.info(f"[S3] Stage 3 output persisted to DB & JSON for {tender_id}")

        # ── Step 4: Real HITL — interactive CLI review ───────────────────────
        from app.cli.hitl_prompt import prompt_approval
        decision = prompt_approval(
            task_type   = "MEETING_REVIEW",
            tender_id   = tender_id,
            data        = result,
            skip_hitl   = skip_hitl,
        )

        if not decision["approved"]:
            logger.warning(f"[S3] Meeting insights REJECTED by {decision['reviewer_id']} — {decision['note']}")
            return {
                "stage_number":  3,
                "stage":         STAGE_3,
                "agent":         agent.name,
                "status":        STATUS_FAILED,
                "output":        result,
                "hitl_required": True,
                "message":       f"Meeting insights rejected: {decision['note']}",
            }

        return {
            "stage_number":  3,
            "stage":         STAGE_3,
            "agent":         agent.name,
            "status":        STATUS_COMPLETED,
            "output":        result,
            "hitl_required": True,
            "hitl_approved": True,
            "hitl_type":     HITL_MEETING_REVIEW,
            "message": (
                f"Stage 3 approved. "
                f"{len(analysis.get('resolved_queries',[]))} queries resolved. "
                f"{len(analysis.get('unresolved_issues',[]))} unresolved issues identified."
            ),
        }

    except Exception as e:
        logger.error(f"[S3] Exception: {e}")
        import traceback
        logger.debug(traceback.format_exc())
        return {
            "stage_number":  3,
            "stage":         STAGE_3,
            "agent":         "MeetingAgent",
            "status":        STATUS_FAILED,
            "output":        None,
            "hitl_required": False,
            "message":       f"Stage 3 failed: {e}",
        }


def _prompt_for_meeting_input(data: dict) -> dict:
    """
    Interactive HITL gate: collect the pre-bid meeting transcript.

    Three sources, in priority order:
      [F] Fetch from Fireflies.ai — lists your recent meetings and lets you
          pick one by number. Requires FIREFLIES_API_KEY in .env.
      [P] Paste a file path to a local .txt transcript.
      [S] Skip Stage 3 entirely (press Enter).
    """
    from app.core.config import settings

    print("\n" + "=" * 62)
    print("  STAGE 3: MEETING TRANSCRIPT REQUIRED")
    print("=" * 62)

    has_fireflies = bool(settings.FIREFLIES_API_KEY)

    if has_fireflies:
        print("  [F] Fetch from Fireflies.ai  (recommended — pick from a list)")
        print("  [P] Paste a local transcript file path (.txt)")
        print("  [S] Skip Stage 3 (press Enter)")
    else:
        print("  FIREFLIES_API_KEY not set in .env — fetch-from-Fireflies disabled.")
        print("  [P] Paste a local transcript file path (.txt)")
        print("  [S] Skip Stage 3 (press Enter)")
    print("-" * 62)

    choice = input(f"  Your choice [{'F/' if has_fireflies else ''}P/S] (default S): ").strip().upper()

    if choice == "F" and has_fireflies:
        return _select_from_fireflies(data)

    if choice == "P" or (choice == "" and not has_fireflies) or choice.startswith("/") or choice.startswith("\\") or ":" in choice:
        # Treat any path-looking input as a paste
        return _paste_transcript_path(data, preselected=choice if choice not in ("", "P") else None)

    logger.info("[S3] Skipping transcript — continuing without one.")
    return data


def _paste_transcript_path(data: dict, preselected: str | None = None) -> dict:
    """Ask the user for a local transcript file path and load it."""
    import os

    path = preselected or input("  Transcript path: ").strip().strip('"').strip("'")

    if not path:
        logger.info("[S3] No transcript path provided. Continuing without one.")
        return data

    if not os.path.exists(path):
        logger.warning(f"[S3] Transcript path not found: {path}. Continuing without one.")
        return data

    try:
        with open(path, "r", encoding="utf-8") as f:
            data["transcript"] = f.read()
        logger.info(f"[S3] Loaded transcript from {path} ({len(data['transcript'])} chars)")
    except Exception as e:
        logger.warning(f"[S3] Failed to read transcript: {e}")

    return data


def _select_from_fireflies(data: dict) -> dict:
    """
    Fetch recent meetings from Fireflies, show a numbered menu, and load the
    selected meeting's transcript into data["transcript"] and data["meeting_id"].
    Falls back to paste-path mode on any failure.
    """
    try:
        from app.services.fireflies_service import FirefliesService
    except Exception as e:
        logger.warning(f"[S3] Could not import FirefliesService: {e}")
        return _paste_transcript_path(data)

    svc = FirefliesService()

    print("\n  Fetching your recent Fireflies meetings...")
    try:
        meetings = svc.list_meetings(limit=20, skip=0)
    except Exception as e:
        logger.warning(f"[S3] Fireflies API call failed: {e}")
        print(f"  ⚠ Fireflies API failed: {e}")
        print("  Falling back to paste-path mode.")
        return _paste_transcript_path(data)

    if not meetings:
        print("  No meetings found on your Fireflies account.")
        print("  Falling back to paste-path mode.")
        return _paste_transcript_path(data)

    # ── Show numbered menu ──────────────────────────────────────────────────
    print(f"\n  Found {len(meetings)} meetings:\n")
    print(f"  {'#':>3}  {'Date':<20}  {'Duration':<10}  {'Title':<40}")
    print("  " + "-" * 76)
    for i, m in enumerate(meetings, start=1):
        title = (m.get("title") or "(untitled)")[:38]
        date = _fmt_date(m.get("date"))
        duration = _fmt_duration(m.get("duration"))
        print(f"  {i:>3}  {date:<20}  {duration:<10}  {title:<40}")
    print()

    # ── Selection loop ──────────────────────────────────────────────────────
    while True:
        raw = input(f"  Select meeting [1-{len(meetings)}], [P]aste path, or Enter to skip: ").strip()

        if not raw:
            logger.info("[S3] User skipped meeting selection.")
            return data

        if raw.upper() == "P":
            return _paste_transcript_path(data)

        try:
            idx = int(raw) - 1
        except ValueError:
            print(f"  Invalid input. Type a number 1-{len(meetings)}, 'P', or Enter.")
            continue

        if idx < 0 or idx >= len(meetings):
            print(f"  Out of range. Type a number 1-{len(meetings)}.")
            continue

        selected = meetings[idx]
        break

    # ── Fetch full transcript ───────────────────────────────────────────────
    meeting_id = selected.get("id")
    title      = selected.get("title") or "(untitled)"
    print(f"\n  Fetching transcript for: {title}...")

    try:
        transcript_data = svc.get_transcript(meeting_id)
    except Exception as e:
        logger.error(f"[S3] Fireflies transcript fetch failed for {meeting_id}: {e}")
        print(f"  ⚠ Fetch failed: {e}")
        print("  Falling back to paste-path mode.")
        return _paste_transcript_path(data)

    transcript_text = (
        transcript_data.get("conversation_text")
        or transcript_data.get("transcript_text")
        or ""
    )

    if not transcript_text or len(transcript_text) < 50:
        logger.warning(f"[S3] Fireflies returned empty/too-short transcript for {meeting_id}.")
        print("  ⚠ Selected meeting has no transcript content yet.")
        print("  Falling back to paste-path mode.")
        return _paste_transcript_path(data)

    data["transcript"]   = transcript_text
    data["meeting_id"]   = meeting_id
    data["meeting_date"] = selected.get("date")

    logger.info(
        f"[S3] Loaded Fireflies transcript (id={meeting_id}, "
        f"{len(transcript_text)} chars, {transcript_data.get('total_sentences', '?')} sentences)"
    )
    print(f"  ✔ Loaded transcript ({len(transcript_text)} chars)")
    return data


def _fmt_date(raw) -> str:
    """Format Fireflies date (ISO string or epoch ms) for the selection menu."""
    if not raw:
        return "?"
    try:
        from datetime import datetime, timezone
        if isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.isdigit()):
            ts = int(raw)
            if ts > 10_000_000_000:
                ts = ts // 1000
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        return str(raw)[:19].replace("T", " ")
    except Exception:
        return str(raw)[:19]


def _fmt_duration(seconds) -> str:
    """Format duration in seconds as 'Nm' or 'Hh Mm'."""
    if not seconds:
        return "?"
    try:
        s = int(float(seconds))
        h, rem = divmod(s, 3600)
        m = rem // 60
        if h:
            return f"{h}h {m}m"
        return f"{m}m"
    except Exception:
        return str(seconds)
