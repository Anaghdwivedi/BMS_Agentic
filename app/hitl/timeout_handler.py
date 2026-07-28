import json
import os
from datetime import datetime
from typing import List
from app.models.hitl_models import HITLTask, HITLStatus, HITLTaskType
from app.core.logger import get_logger
from app.services.email_service import EmailService

logger = get_logger(__name__)

DB_PATH = "outputs/hitl_tasks.json"

class TimeoutHandler:
    """
    Checks for tasks that have passed their 'expires_at' time.
    Automatically approves them if they are still in WAITING status.
    """

    def check_timeouts(self) -> int:
        """
        Scans all tasks and auto-approves expired ones.
        Returns the number of tasks updated.
        """
        if not os.path.exists(DB_PATH):
            return 0

        tasks = self._load_all()
        now = datetime.now()
        updated_count = 0

        for t in tasks:
            if t.status == HITLStatus.WAITING:
                # Compare expires_at (considering it might be a string or datetime)
                expires_at = t.expires_at
                if isinstance(expires_at, str):
                    expires_at = datetime.fromisoformat(expires_at)
                
                if now > expires_at:
                    t.status = HITLStatus.AUTO_APPROVED
                    t.message = "System auto-approved after timeout."
                    updated_count += 1
                    logger.info(f"[TimeoutHandler] Task {t.task_id} auto-approved.")
                    
                    # ── Trigger Email Dispatch ──────────────────────────────
                    if t.type == HITLTaskType.QUERY_APPROVAL:
                        queries = t.data.get("queries_generated", [])
                        EmailService().send_tender_queries(
                            to_email="tender.authority@example.com",
                            queries=queries,
                            tender_id=t.tender_id or "UNKNOWN"
                        )

        if updated_count > 0:
            self._save_all(tasks)
        
        return updated_count

    def _load_all(self) -> List[HITLTask]:
        try:
            with open(DB_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                return [HITLTask(**item) for item in data]
        except Exception as e:
            logger.error(f"[TimeoutHandler] Failed to load tasks: {e}")
            return []

    def _save_all(self, tasks: List[HITLTask]):
        with open(DB_PATH, "w", encoding="utf-8") as f:
            json.dump([t.model_dump() for t in tasks], f, indent=2, default=str)
