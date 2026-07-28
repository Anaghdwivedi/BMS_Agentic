"""
API endpoint tests using FastAPI TestClient.

Auth is open (BMS_API_KEY="" set in conftest.py) so all endpoints are accessible
without a Bearer token. Tests verify status codes and response shapes only —
no real LLM calls are made because we never trigger /process-document or
/run-pipeline in this suite.
"""
import io
import pytest


# ── Root & Health ──────────────────────────────────────────────────────────────

def test_root_returns_200(client):
    r = client.get("/")
    assert r.status_code == 200
    data = r.json()
    assert "status" in data


def test_health_has_required_keys(client):
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert "status" in data
    assert "app" in data
    assert "version" in data
    assert "services" in data
    assert "api" in data["services"]
    assert "database" in data["services"]


def test_health_status_is_string(client):
    r = client.get("/health")
    assert isinstance(r.json()["status"], str)


# ── Metrics ────────────────────────────────────────────────────────────────────

def test_metrics_has_required_keys(client):
    r = client.get("/metrics")
    assert r.status_code == 200
    data = r.json()
    assert "total_tenders" in data
    assert "active_jobs" in data
    assert "jobs_by_status" in data
    assert "pending_hitl" in data
    assert "llm_cache" in data


def test_metrics_llm_cache_has_stats(client):
    r = client.get("/metrics")
    cache = r.json()["llm_cache"]
    assert "size" in cache
    assert "hits" in cache
    assert "misses" in cache
    assert "hit_rate" in cache


# ── Pipeline Stages ────────────────────────────────────────────────────────────

def test_pipeline_stages_returns_13_stages(client):
    r = client.get("/pipeline/stages")
    assert r.status_code == 200
    data = r.json()
    stages = data.get("stages", [])
    assert len(stages) == 13


def test_pipeline_stages_with_nonexistent_tender_still_returns_13(client):
    r = client.get("/pipeline/stages?tender_id=nonexistent_xyz")
    assert r.status_code == 200
    assert len(r.json().get("stages", [])) == 13


def test_pipeline_stages_first_stage_number_is_1(client):
    r = client.get("/pipeline/stages")
    stages = r.json()["stages"]
    assert stages[0]["num"] == 1


def test_pipeline_stages_last_stage_number_is_13(client):
    r = client.get("/pipeline/stages")
    stages = r.json()["stages"]
    assert stages[-1]["num"] == 13


# ── Tenders ────────────────────────────────────────────────────────────────────

def test_list_tenders_returns_valid_shape(client):
    r = client.get("/tenders")
    assert r.status_code == 200
    data = r.json()
    assert "total" in data
    assert "tenders" in data
    assert isinstance(data["tenders"], list)


def test_get_tender_not_found_returns_404(client):
    r = client.get("/tenders/nonexistent_tender_zzz")
    assert r.status_code == 404


def test_get_stage_output_stage_zero_returns_400(client):
    r = client.get("/tenders/any_tender/stage/0")
    assert r.status_code == 400


def test_get_stage_output_stage_14_returns_400(client):
    r = client.get("/tenders/any_tender/stage/14")
    assert r.status_code == 400


def test_get_stage_output_valid_range_nonexistent_tender_returns_404(client):
    r = client.get("/tenders/nonexistent_tender_zzz/stage/1")
    assert r.status_code == 404


# ── HITL ───────────────────────────────────────────────────────────────────────

def test_hitl_pending_returns_valid_shape(client):
    r = client.get("/hitl/pending")
    assert r.status_code == 200
    data = r.json()
    assert "total" in data
    assert "tasks" in data
    assert isinstance(data["tasks"], list)


def test_hitl_pending_total_matches_tasks_length(client):
    r = client.get("/hitl/pending")
    data = r.json()
    assert data["total"] == len(data["tasks"])


# ── Jobs ───────────────────────────────────────────────────────────────────────

def test_pipeline_job_not_found_returns_404(client):
    r = client.get("/pipeline/jobs/unknown_job_id_xyz_abc")
    assert r.status_code == 404


# ── Upload validation ──────────────────────────────────────────────────────────

def test_upload_tender_wrong_filetype_returns_400(client):
    fake = io.BytesIO(b"not a pdf")
    r = client.post(
        "/upload-tender",
        files={"file": ("document.txt", fake, "text/plain")},
    )
    assert r.status_code == 400



def test_upload_transcript_wrong_filetype_returns_400(client):
    fake = io.BytesIO(b"binary garbage")
    r = client.post(
        "/upload-transcript",
        files={"file": ("meeting.exe", fake, "application/octet-stream")},
    )
    assert r.status_code == 400


def test_upload_transcript_txt_accepted(client):
    fake_txt = io.BytesIO(b"Meeting transcript content here.")
    r = client.post(
        "/upload-transcript",
        files={"file": ("meeting.txt", fake_txt, "text/plain")},
    )
    assert r.status_code != 400


def test_upload_corrigendum_wrong_filetype_returns_400(client):
    fake = io.BytesIO(b"spreadsheet data")
    r = client.post(
        "/upload-corrigendum",
        files={"file": ("amendment.csv", fake, "text/csv")},
    )
    assert r.status_code == 400


def test_upload_corrigendum_pdf_accepted(client):
    fake_pdf = io.BytesIO(b"%PDF-1.4 corrigendum")
    r = client.post(
        "/upload-corrigendum",
        files={"file": ("corrigendum.pdf", fake_pdf, "application/pdf")},
    )
    assert r.status_code != 400
