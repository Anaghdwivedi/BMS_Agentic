"""
API Routes
==========
Location: app/api/routes.py

Public endpoints:
  GET  /                                → health check
  GET  /health                          → detailed health
  GET  /dashboard                       → frontend UI
  GET  /tenders                         → list all tenders
  GET  /tenders/{tender_id}             → tender detail + pipeline status
  GET  /tenders/{tender_id}/stage/{n}   → stage output (1-13)
  GET  /pipeline/stages                 → stage list (?tender_id= for live status)
  GET  /pipeline/runs                   → recent pipeline runs
  GET  /pipeline/runs/{pid}             → single run detail
  GET  /pipeline/jobs/{job_id}          → background job status
  GET  /hitl/pending                    → pending HITL tasks

Auth-required endpoints:
  POST /process-document                → process tender text
  POST /upload-tender                   → upload PDF + process
  POST /upload-transcript               → upload meeting transcript (Stage 3 input)
  POST /upload-corrigendum              → upload corrigendum PDF (Stage 5 input)
  POST /upload-company-profile          → upload company profile PDF
  POST /run-pipeline                    → start full pipeline (background)
  POST /pipeline/resume                 → resume pipeline from stage N (background)
  POST /hitl/{id}/approve               → approve HITL task
  POST /hitl/{id}/reject                → reject HITL task
"""
import os
import re
import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Request, Depends, Query, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse

from app.models.request_models  import PipelineRequest, DocumentRequest, HITLActionRequest, ResumeRequest
from app.models.response_models import PipelineResponse, HealthResponse
from app.api.deps    import require_role
from app.core.auth   import ROLE_ANALYST, ROLE_REVIEWER, ROLE_ADMIN
from app.core.config import settings
from app.core.logger import get_logger

logger   = get_logger(__name__)
router   = APIRouter()
_TEMPLATE_DIR = Path(__file__).parent.parent / "templates"

UPLOAD_DIR       = "input"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(os.path.join(UPLOAD_DIR, "transcripts"),       exist_ok=True)
os.makedirs(os.path.join(UPLOAD_DIR, "corrigenda"),        exist_ok=True)
os.makedirs(os.path.join(UPLOAD_DIR, "company_profiles"),  exist_ok=True)

# Singleton approval manager — shared across requests
from app.hitl.approval import ApprovalManager
_approval_manager = ApprovalManager()

# ── Background pipeline job registry ──────────────────────────────────────────
# In-memory; survives only for the lifetime of the server process.
# Each entry: {status, tender_id, started_at, message, result}
_pipeline_jobs: dict = {}
_jobs_lock = threading.Lock()


def _start_pipeline_job(job_id: str, workflow_data: dict) -> None:
    """Thread target: run the full pipeline and record outcome in _pipeline_jobs."""
    from datetime import datetime
    with _jobs_lock:
        _pipeline_jobs[job_id]["status"]     = "RUNNING"
        _pipeline_jobs[job_id]["started_at"] = datetime.utcnow().isoformat() + "Z"

    try:
        from app.workflows.main_workflow import run_main_workflow
        result = run_main_workflow(workflow_data, skip_hitl=True)
        with _jobs_lock:
            _pipeline_jobs[job_id].update({
                "status":     result.get("status", "COMPLETED"),
                "tender_id":  result.get("tender_id") or workflow_data.get("tender_id"),
                "message":    result.get("message", "Pipeline finished."),
                "result":     {
                    k: v for k, v in result.items()
                    if k not in ("results",)  # omit bulky stage details
                },
                "finished_at": datetime.utcnow().isoformat() + "Z",
            })
    except Exception as exc:
        from datetime import datetime
        with _jobs_lock:
            _pipeline_jobs[job_id].update({
                "status":      "ERROR",
                "message":     str(exc),
                "finished_at": datetime.utcnow().isoformat() + "Z",
            })

# ── Filename sanitization ──────────────────────────────────────────────────────

_SAFE_FILENAME = re.compile(r"[^a-zA-Z0-9._\-]")


def _safe_upload_name(raw: str) -> str:
    """Strip directory components and replace unsafe characters."""
    name = os.path.basename(raw or "upload.pdf")
    name = _SAFE_FILENAME.sub("_", name)
    return name or "upload.pdf"


# ── Health ─────────────────────────────────────────────────────────────────────

@router.get("/", tags=["Health"])
async def root():
    return {
        "status":       "running",
        "app":          settings.APP_NAME,
        "version":      settings.APP_VERSION,
        "active_phase": "Phase 1 — Document Agent",
    }


@router.get("/health", tags=["Health"])
async def health():
    services = {"api": True}

    try:
        from app.core.database import db as _db
        result = _db.fetch("SELECT 1 AS ok", [])
        services["database"] = result is not None
    except Exception:
        services["database"] = False

    try:
        from app.rag.vector_store import CHROMA_AVAILABLE
        services["chromadb"] = CHROMA_AVAILABLE
    except Exception:
        services["chromadb"] = False

    all_ok = all(services.values())
    return {
        "status":   "healthy" if all_ok else "degraded",
        "app":      settings.APP_NAME,
        "version":  settings.APP_VERSION,
        "services": services,
    }


@router.get("/metrics", tags=["Observability"])
async def metrics():
    """Operational metrics: tender count, active jobs, HITL queue, LLM cache."""
    from app.core.database import db as _db
    from app.services.llm_service import get_cache_stats

    try:
        tenders = _db.fetch_all_tenders(limit=10000)
        total_tenders = len(tenders)
    except Exception:
        total_tenders = -1

    with _jobs_lock:
        jobs_snapshot = dict(_pipeline_jobs)

    job_counts: dict = {}
    for job in jobs_snapshot.values():
        s = job.get("status", "UNKNOWN")
        job_counts[s] = job_counts.get(s, 0) + 1

    active_jobs = sum(1 for j in jobs_snapshot.values() if j.get("status") in ("QUEUED", "RUNNING"))

    try:
        pending_hitl = len(_approval_manager.get_pending_tasks())
    except Exception:
        pending_hitl = -1

    return {
        "total_tenders":  total_tenders,
        "active_jobs":    active_jobs,
        "jobs_by_status": job_counts,
        "pending_hitl":   pending_hitl,
        "llm_cache":      get_cache_stats(),
    }


# ── Dashboard ──────────────────────────────────────────────────────────────────

@router.get("/dashboard", response_class=HTMLResponse, tags=["Frontend"])
async def dashboard(request: Request):
    html = (_TEMPLATE_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace("{{ app_name }}", settings.APP_NAME)
    html = html.replace("{{ app_version }}", settings.APP_VERSION)
    return HTMLResponse(content=html)


# ── Phase 1: Document Agent Endpoints ─────────────────────────────────────────

@router.post("/process-document", tags=["Phase 1 — Document Agent"])
async def process_document(
    payload: PipelineRequest,
    _: dict = Depends(require_role(ROLE_ANALYST)),
):
    """
    Process tender via TEXT input. Runs Stage 1 (Document Agent) only.
    Returns structured JSON extraction result.
    """
    logger.info(f"[API] /process-document | {len(payload.tender)} chars")

    from app.agents.document_agent import DocumentAgent
    agent  = DocumentAgent()
    result = agent.process({"tender": payload.tender})
    return result


@router.post("/upload-tender", tags=["Phase 1 — Document Agent"])
async def upload_tender(
    file: UploadFile = File(...),
    _: dict = Depends(require_role(ROLE_ANALYST)),
):
    """
    Upload a PDF tender file → process through Document Agent.
    Max 10 MB. Filename sanitized before disk write.
    """
    # Sanitize filename — prevents path traversal
    safe_name = _safe_upload_name(file.filename or "")
    if not safe_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files accepted.")

    # Read entire body to enforce size limit before touching disk
    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum size is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )

    file_path = os.path.join(UPLOAD_DIR, safe_name)

    with open(file_path, "wb") as f:
        f.write(content)

    logger.info(f"[API] /upload-tender | saved: {safe_name} ({len(content)} bytes)")

    try:
        from app.agents.document_agent import DocumentAgent
        agent  = DocumentAgent()
        result = agent.process({"file_path": file_path})
        return result
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)
            logger.info(f"[API] Cleaned up: {safe_name}")


# ── Full Pipeline ──────────────────────────────────────────────────────────────

@router.post("/run-pipeline", tags=["Pipeline"])
async def run_pipeline_endpoint(
    payload: PipelineRequest,
    _: dict = Depends(require_role(ROLE_ANALYST)),
):
    """
    Start the full 13-stage pipeline in a background thread.
    Returns a job_id immediately — poll GET /pipeline/jobs/{job_id} for status.
    All HITL gates are auto-approved in API mode; use POST /hitl/{id}/approve
    for manual HITL decisions on tasks created by agents.
    """
    from datetime import datetime

    job_id = f"job_{uuid.uuid4().hex[:8]}"
    workflow_data = {
        "tender":      payload.tender,
        "vendor_id":   payload.vendor_id,
        "eval_method": payload.eval_method or "QCBS",
        "metadata":    payload.metadata or {},
    }
    with _jobs_lock:
        _pipeline_jobs[job_id] = {
            "status":      "QUEUED",
            "tender_id":   None,
            "queued_at":   datetime.utcnow().isoformat() + "Z",
            "started_at":  None,
            "finished_at": None,
            "message":     "Pipeline queued — starting shortly.",
            "result":      None,
        }

    t = threading.Thread(target=_start_pipeline_job, args=(job_id, workflow_data), daemon=True)
    t.start()

    logger.info(f"[API] /run-pipeline | job_id={job_id}")
    return {"job_id": job_id, "status": "QUEUED", "message": "Pipeline started in background."}


@router.post("/pipeline/resume", tags=["Pipeline"])
async def resume_pipeline_endpoint(
    payload: ResumeRequest,
    _: dict = Depends(require_role(ROLE_ANALYST)),
):
    """
    Resume a pipeline from a specific stage (1-13).
    Useful after HITL rejection or manual intervention.
    Returns a job_id for polling.
    """
    from datetime import datetime

    job_id = f"job_{uuid.uuid4().hex[:8]}"
    workflow_data = {
        "tender_id":   payload.tender_id,
        "start_at":    payload.start_at,
        "eval_method": payload.eval_method or "QCBS",
        "metadata":    payload.metadata or {},
    }
    with _jobs_lock:
        _pipeline_jobs[job_id] = {
            "status":      "QUEUED",
            "tender_id":   payload.tender_id,
            "queued_at":   datetime.utcnow().isoformat() + "Z",
            "started_at":  None,
            "finished_at": None,
            "message":     f"Resuming pipeline from stage {payload.start_at}.",
            "result":      None,
        }

    t = threading.Thread(target=_start_pipeline_job, args=(job_id, workflow_data), daemon=True)
    t.start()

    logger.info(f"[API] /pipeline/resume | job_id={job_id} | tender={payload.tender_id} | stage={payload.start_at}")
    return {
        "job_id":    job_id,
        "status":    "QUEUED",
        "tender_id": payload.tender_id,
        "start_at":  payload.start_at,
        "message":   f"Resume queued from stage {payload.start_at}.",
    }


@router.get("/pipeline/jobs/{job_id}", tags=["Pipeline"])
async def get_job_status(job_id: str):
    """Poll background pipeline job status."""
    with _jobs_lock:
        job = _pipeline_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return job


@router.get("/pipeline/stages", tags=["Pipeline"])
async def pipeline_stages(tender_id: str = Query(default=None, description="Optional tender_id for live completion status")):
    """
    List all 13 stages.
    Pass ?tender_id=XXX to reflect actual DB completion status for that tender.
    """
    stage_meta = [
        (1,  "Tender Understanding"),
        (2,  "Initial Pre-Bid Query Generation"),
        (3,  "Pre-Bid Meeting"),
        (4,  "Post-Meeting Query Refinement"),
        (5,  "Corrigendum Tracking"),
        (6,  "Bid Preparation Planning"),
        (7,  "Bid Document Drafting"),
        (8,  "Eligibility Validation"),
        (9,  "Technical Evaluation (QCBS)"),
        (10, "Financial Evaluation (QCBS)"),
        (11, "Decision Engine (QCBS/L1)"),
        (12, "Reflection + Guardrails"),
        (13, "Final Output + Reporting"),
    ]

    stage_status: dict = {}
    if tender_id:
        try:
            from app.core.database import db
            stage_status = db.fetch_pipeline_status(tender_id)
        except Exception:
            pass

    stages = []
    for num, name in stage_meta:
        if tender_id and stage_status:
            done   = stage_status.get(f"stage_{num}", False)
            status = "COMPLETED" if done else "PENDING"
        else:
            status = "ACTIVE" if num == 1 else "AVAILABLE"
        stages.append({"num": num, "name": name, "status": status})

    return {"total": 13, "tender_id": tender_id, "stages": stages}


# ── Pipeline Runs ──────────────────────────────────────────────────────────────

@router.get("/pipeline/runs", tags=["Pipeline"])
async def get_runs():
    try:
        from app.db.session import get_db
        from app.db.crud import get_recent_pipeline_runs
        db   = next(get_db())
        runs = get_recent_pipeline_runs(db, limit=20)
        return {"total": len(runs), "runs": [
            {"pipeline_id": r.pipeline_id, "status": r.status,
             "started_at":  str(r.started_at)} for r in runs
        ]}
    except Exception:
        return {"total": 0, "runs": [], "note": "DB not connected"}


@router.get("/pipeline/runs/{pid}", tags=["Pipeline"])
async def get_run(pid: str):
    try:
        from app.db.session import get_db
        from app.db.crud import get_pipeline_run
        db  = next(get_db())
        run = get_pipeline_run(db, pid.upper())
        if not run:
            raise HTTPException(404, f"Pipeline '{pid}' not found.")
        return {
            "pipeline_id": run.pipeline_id,
            "status":      run.status,
            "input":       run.input_data,
            "output":      run.final_output,
        }
    except HTTPException:
        raise
    except Exception as e:
        return {"error": str(e)}


# ── HITL ───────────────────────────────────────────────────────────────────────

@router.get("/hitl/pending", tags=["HITL"])
async def pending_hitl():
    """Get all pending HITL tasks waiting for human action."""
    tasks = _approval_manager.get_pending_tasks()
    return {
        "total": len(tasks),
        "tasks": [
            {
                "task_id":    t.task_id,
                "type":       str(t.type),
                "tender_id":  t.tender_id,
                "created_at": str(t.created_at),
                "expires_at": str(t.expires_at),
            }
            for t in tasks
        ],
    }


@router.post("/hitl/{task_id}/approve", tags=["HITL"])
async def approve_hitl(
    task_id: str,
    body: HITLActionRequest,
    _: dict = Depends(require_role(ROLE_REVIEWER)),
):
    """Human approves a HITL task."""
    updated = _approval_manager.approve_task(
        task_id, body.comment or "Approved via API"
    )
    if not updated:
        raise HTTPException(
            status_code=404,
            detail=f"HITL task '{task_id}' not found or already resolved.",
        )
    logger.info(f"[API] HITL {task_id} APPROVED")
    return {"success": True, "task_id": task_id, "action": "APPROVED"}


@router.post("/hitl/{task_id}/reject", tags=["HITL"])
async def reject_hitl(
    task_id: str,
    body: HITLActionRequest,
    _: dict = Depends(require_role(ROLE_REVIEWER)),
):
    """Human rejects a HITL task."""
    updated = _approval_manager.reject_task(
        task_id, body.comment or "Rejected via API"
    )
    if not updated:
        raise HTTPException(
            status_code=404,
            detail=f"HITL task '{task_id}' not found or already resolved.",
        )
    logger.info(f"[API] HITL {task_id} REJECTED")
    return {"success": True, "task_id": task_id, "action": "REJECTED"}


# ── Tender Management ──────────────────────────────────────────────────────────

@router.get("/tenders", tags=["Tenders"])
async def list_tenders(limit: int = Query(default=50, ge=1, le=200)):
    """List all tenders with the highest completed stage for each."""
    try:
        from app.core.database import db as _db
        tenders = _db.fetch_all_tenders(limit=limit)
        result  = []
        for row in tenders:
            tid    = row["tender_id"]
            status = _db.fetch_pipeline_status(tid)
            # Highest stage number where DB row exists
            done_stages = [n for n in range(1, 14) if status.get(f"stage_{n}")]
            result.append({
                "tender_id":    tid,
                "created_at":   row["created_at"],
                "stages_done":  len(done_stages),
                "latest_stage": max(done_stages) if done_stages else 0,
            })
        return {"total": len(result), "tenders": result}
    except Exception as e:
        logger.error(f"[API] /tenders error: {e}")
        return {"total": 0, "tenders": [], "note": str(e)}


@router.get("/tenders/{tender_id}", tags=["Tenders"])
async def get_tender(tender_id: str):
    """
    Tender detail — Stage 1 extracted summary + per-stage completion status.
    """
    from app.core.database import db as _db

    summary = _db.fetch_stage1_summary(tender_id)
    if summary is None:
        raise HTTPException(status_code=404, detail=f"Tender '{tender_id}' not found.")

    stage_status = _db.fetch_pipeline_status(tender_id)
    done_stages  = [n for n in range(1, 14) if stage_status.get(f"stage_{n}")]

    return {
        "tender_id":    tender_id,
        "stages_done":  len(done_stages),
        "latest_stage": max(done_stages) if done_stages else 0,
        "stage_status": stage_status,
        "summary":      summary,
    }


@router.get("/tenders/{tender_id}/stage/{stage_num}", tags=["Tenders"])
async def get_stage_output(tender_id: str, stage_num: int):
    """
    Retrieve the stored JSON output for a specific pipeline stage (1-13).
    """
    if stage_num < 1 or stage_num > 13:
        raise HTTPException(status_code=400, detail="stage_num must be 1-13.")

    from app.core.database import db as _db

    output = _db.fetch_stage_output(tender_id, stage_num)
    if output is None:
        raise HTTPException(
            status_code=404,
            detail=f"Stage {stage_num} output not found for tender '{tender_id}'.",
        )
    return {"tender_id": tender_id, "stage": stage_num, "output": output}


# ── Additional File Upload Endpoints ──────────────────────────────────────────

@router.post("/upload-transcript", tags=["Uploads"])
async def upload_transcript(
    file: UploadFile = File(...),
    _: dict = Depends(require_role(ROLE_ANALYST)),
):
    """
    Upload a meeting transcript (.txt or .pdf) for Stage 3 (Pre-Bid Meeting).
    Returns the saved file path to pass as 'transcript_path' in /pipeline/resume.
    """
    safe_name = _safe_upload_name(file.filename or "transcript.txt")
    if not any(safe_name.lower().endswith(ext) for ext in (".txt", ".pdf")):
        raise HTTPException(status_code=400, detail="Only .txt or .pdf transcripts accepted.")

    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum size is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )

    dest = os.path.join(UPLOAD_DIR, "transcripts", safe_name)
    with open(dest, "wb") as f:
        f.write(content)

    logger.info(f"[API] /upload-transcript | saved: {safe_name} ({len(content)} bytes)")
    return {
        "saved_path":  dest,
        "filename":    safe_name,
        "size_bytes":  len(content),
        "usage": "Pass 'transcript_path' in your /pipeline/resume body to use in Stage 3.",
    }


@router.post("/upload-corrigendum", tags=["Uploads"])
async def upload_corrigendum(
    file: UploadFile = File(...),
    _: dict = Depends(require_role(ROLE_ANALYST)),
):
    """
    Upload a corrigendum PDF for Stage 5 (Corrigendum Tracking).
    Returns the saved file path to pass as 'corrigendum_pdf_path' in /pipeline/resume.
    """
    safe_name = _safe_upload_name(file.filename or "corrigendum.pdf")
    if not safe_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF corrigenda accepted.")

    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum size is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )

    dest = os.path.join(UPLOAD_DIR, "corrigenda", safe_name)
    with open(dest, "wb") as f:
        f.write(content)

    logger.info(f"[API] /upload-corrigendum | saved: {safe_name} ({len(content)} bytes)")
    return {
        "saved_path":  dest,
        "filename":    safe_name,
        "size_bytes":  len(content),
        "usage": "Pass 'corrigendum_pdf_path' in your /pipeline/resume body to use in Stage 5.",
    }


@router.post("/upload-company-profile", tags=["Uploads"])
async def upload_company_profile(
    file: UploadFile = File(...),
    _: dict = Depends(require_role(ROLE_ANALYST)),
):
    """
    Upload a company profile PDF for gap analysis in Stage 2.
    Returns the saved file path to pass as 'company_profile_path' in /run-pipeline.
    """
    safe_name = _safe_upload_name(file.filename or "company_profile.pdf")
    if not safe_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF company profiles accepted.")

    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum size is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )

    dest = os.path.join(UPLOAD_DIR, "company_profiles", safe_name)
    with open(dest, "wb") as f:
        f.write(content)

    logger.info(f"[API] /upload-company-profile | saved: {safe_name} ({len(content)} bytes)")
    return {
        "saved_path":  dest,
        "filename":    safe_name,
        "size_bytes":  len(content),
        "usage": "Pass 'company_profile_path' in your /run-pipeline body to use in Stage 2.",
    }
