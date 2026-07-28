import json
import os
import tempfile
import threading
from datetime import datetime, timedelta
from typing import List, Optional

from app.models.hitl_models import HITLTask, HITLStatus, HITLTaskType
from app.core.logger import get_logger
from app.core.constants import HITL_TIMEOUT_SECONDS
from app.services.email_service import EmailService

logger = get_logger(__name__)

DB_PATH = os.path.join("outputs", "hitl_tasks.json")


class ApprovalManager:
    """
    Thread-safe HITL task manager backed by an atomic JSON file.

    All mutations go through a threading.Lock to prevent race conditions
    when the FastAPI server handles concurrent requests. Writes use a
    temp-file + os.replace() pattern so the file is never left in a
    partially-written state.
    """

    def __init__(self):
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        self.email_service = EmailService()
        if not os.path.exists(DB_PATH):
            self._write_atomic([])

    # ── Public API ─────────────────────────────────────────────────────────────

    def create_task(
        self,
        task_type: HITLTaskType,
        data: dict,
        tender_id: str = None,
    ) -> HITLTask:
        """Create a new HITL task that waits for human approval."""
        import uuid

        now = datetime.now()
        task = HITLTask(
            task_id    = f"task_{uuid.uuid4().hex[:8]}",
            type       = task_type,
            tender_id  = tender_id,
            data       = data,
            status     = HITLStatus.WAITING,
            created_at = now,
            expires_at = now + timedelta(seconds=HITL_TIMEOUT_SECONDS),
        )

        with self._lock:
            tasks = self._read()
            tasks.append(task)
            self._write_atomic(tasks)

        logger.info(f"[ApprovalManager] Created HITL task {task.task_id}")
        return task

    def get_task(self, task_id: str) -> Optional[HITLTask]:
        with self._lock:
            tasks = self._read()
        return next((t for t in tasks if t.task_id == task_id), None)

    def get_pending_tasks(self) -> List[HITLTask]:
        """Return all tasks currently in WAITING state."""
        with self._lock:
            tasks = self._read()
        return [t for t in tasks if t.status == HITLStatus.WAITING]

    def approve_task(self, task_id: str, message: str = "Approved by user") -> bool:
        return self._update_status(task_id, HITLStatus.APPROVED, message)

    def reject_task(self, task_id: str, message: str = "Rejected by user") -> bool:
        return self._update_status(task_id, HITLStatus.REJECTED, message)

    # ── Internal ───────────────────────────────────────────────────────────────

    def _update_status(self, task_id: str, status: HITLStatus, message: str) -> bool:
        task_for_email = None

        with self._lock:
            tasks = self._read()
            updated = False
            for t in tasks:
                if t.task_id == task_id:
                    t.status  = status
                    t.message = message
                    updated   = True
                    if status in (HITLStatus.APPROVED, HITLStatus.AUTO_APPROVED):
                        task_for_email = t
                    break

            if updated:
                self._write_atomic(tasks)
                logger.info(f"[ApprovalManager] Task {task_id} → {status}")

        if task_for_email and task_for_email.type == HITLTaskType.QUERY_APPROVAL:
            queries   = task_for_email.data.get("queries_generated", [])
            tender_id = task_for_email.tender_id or "UNKNOWN"
            to_email  = task_for_email.data.get("to_email") or os.getenv(
                "DEFAULT_TO_EMAIL", "tender.authority@example.com"
            )
            logger.info(f"[ApprovalManager] Dispatching query email for {tender_id}…")
            self.email_service.send_tender_queries(
                to_email=to_email,
                queries=queries,
                tender_id=tender_id,
            )

        return updated

    def _read(self) -> List[HITLTask]:
        """Read all tasks from disk. Caller must hold self._lock."""
        try:
            with open(DB_PATH, "r", encoding="utf-8") as f:
                return [HITLTask(**item) for item in json.load(f)]
        except Exception as e:
            logger.error(f"[ApprovalManager] Failed to read tasks: {e}")
            return []

    def _write_atomic(self, tasks: List[HITLTask]) -> None:
        """Write atomically via a temp file in the same directory."""
        dir_path  = os.path.dirname(DB_PATH)
        payload   = json.dumps([t.model_dump() for t in tasks], indent=2, default=str)
        fd, tmp   = tempfile.mkstemp(dir=dir_path, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp, DB_PATH)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
