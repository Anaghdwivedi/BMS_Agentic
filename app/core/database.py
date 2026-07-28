"""
Database Utility
================
Location: app/core/database.py

Thread-safe SQLite wrapper with WAL mode enabled.
Uses sqlite3 as a local persistent store.
"""
import sqlite3
import json
import os
import re
import threading
from app.core.config import settings
from app.core.logger import get_logger

logger = get_logger(__name__)

DB_PATH = "data/bid_automation.db"

# Regex for safe tender_id / stage_name in filesystem paths
_SAFE_NAME = re.compile(r"[^a-zA-Z0-9_\-]")


def _sanitize_path_component(value: str) -> str:
    """Strip any character that is not alphanumeric, underscore, or hyphen."""
    return _SAFE_NAME.sub("", value or "UNKNOWN")[:128]


class Database:
    def __init__(self):
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        # WAL mode: allows concurrent reads while writing
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._initialize_tables()

    def _initialize_tables(self):
        """Create tables if they don't exist."""
        cursor = self.conn.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage1_outputs (
                tender_id TEXT PRIMARY KEY,
                summary_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage2_outputs (
                tender_id TEXT PRIMARY KEY,
                output_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage3_outputs (
                tender_id TEXT PRIMARY KEY,
                output_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage4_outputs (
                tender_id TEXT PRIMARY KEY,
                output_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage5_outputs (
                tender_id TEXT PRIMARY KEY,
                changes_json TEXT,
                updated_summary_json TEXT,
                hitl_approved_at TIMESTAMP,
                hitl_approved_by TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS corrigendum_approvals (
                tender_id TEXT PRIMARY KEY,
                is_approved BOOLEAN DEFAULT 0,
                reviewer_id TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage6_outputs (
                tender_id TEXT PRIMARY KEY,
                plan_json TEXT,
                hitl_approved_at TIMESTAMP,
                hitl_approved_by TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage7_outputs (
                tender_id        TEXT PRIMARY KEY,
                tq_json          TEXT,
                pq_json          TEXT,
                receipt_json     TEXT,
                submitted_at     TIMESTAMP,
                hitl_approved_at TIMESTAMP,
                hitl_approved_by TEXT,
                created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage8_outputs (
                tender_id          TEXT PRIMARY KEY,
                report_json        TEXT,
                eligibility_status TEXT,
                eligibility_score  INTEGER,
                hitl_approved_at   TIMESTAMP,
                hitl_approved_by   TEXT,
                created_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage9_outputs (
                tender_id                  TEXT PRIMARY KEY,
                score_json                 TEXT,
                quality_score              REAL,
                qcbs_quality_contribution  REAL,
                grade                      TEXT,
                hitl_approved_at           TIMESTAMP,
                hitl_approved_by           TEXT,
                created_at                 TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage10_outputs (
                tender_id                    TEXT PRIMARY KEY,
                score_json                   TEXT,
                financial_score              REAL,
                qcbs_financial_contribution  REAL,
                total_bid_value_inr          REAL,
                budget_utilization_pct       REAL,
                hitl_approved_at             TIMESTAMP,
                hitl_approved_by             TEXT,
                created_at                   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage11_outputs (
                tender_id             TEXT PRIMARY KEY,
                report_json           TEXT,
                final_qcbs_score      REAL,
                evaluation_method     TEXT,
                award_decision        TEXT,
                decision_confidence   TEXT,
                hitl_approved_at      TIMESTAMP,
                hitl_approved_by      TEXT,
                created_at            TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage12_outputs (
                tender_id           TEXT PRIMARY KEY,
                report_json         TEXT,
                total_rules         INTEGER,
                passed_rules        INTEGER,
                failed_rules        INTEGER,
                is_clean            BOOLEAN,
                hitl_approved_at    TIMESTAMP,
                hitl_approved_by    TEXT,
                created_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stage13_outputs (
                tender_id           TEXT PRIMARY KEY,
                report_path         TEXT,
                summary_json        TEXT,
                generated_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                hitl_approved_at    TIMESTAMP,
                hitl_approved_by    TEXT,
                FOREIGN KEY(tender_id) REFERENCES stage1_outputs(tender_id)
            )
        """)

        # ── Users table (Phase 8: multi-user RBAC) ────────────────────────────
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id              TEXT PRIMARY KEY,
                username        TEXT UNIQUE NOT NULL,
                email           TEXT UNIQUE,
                hashed_password TEXT NOT NULL,
                role            TEXT NOT NULL DEFAULT 'viewer',
                is_active       INTEGER NOT NULL DEFAULT 1,
                created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users(username)"
        )

        # Index on created_at for time-range queries
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_stage1_created ON stage1_outputs(created_at)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_stage11_decision ON stage11_outputs(award_decision)"
        )

        self.conn.commit()

    def fetch(self, query: str, *args):
        """Fetch a single row. Thread-safe."""
        params = args
        if len(args) == 1 and isinstance(args[0], (list, tuple)):
            params = args[0]

        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute(query, params)
                row = cursor.fetchone()
                return dict(row) if row else None
            except Exception as e:
                logger.error(f"[DB] Fetch error: {e} | Query: {query} | Params: {params}")
                return None

    def execute(self, query: str, params: list) -> bool:
        """Execute INSERT/UPDATE/DELETE. Thread-safe."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute(query, params)
                self.conn.commit()
                return True
            except Exception as e:
                logger.error(f"[DB] Execute error: {e}")
                self.conn.rollback()
                return False

    def stage_exists(self, table: str, tender_id: str) -> bool:
        """Return True if a completed row already exists for this tender+stage."""
        safe_table = _sanitize_path_component(table)
        row = self.fetch(
            f"SELECT tender_id FROM {safe_table} WHERE tender_id = ?", tender_id
        )
        return row is not None

    # ── Stage-specific helpers ─────────────────────────────────────────────────

    def fetch_stage1_summary(self, tender_id: str) -> dict:
        row = self.fetch("SELECT summary_json FROM stage1_outputs WHERE tender_id = ?", tender_id)
        if row and row["summary_json"]:
            return json.loads(row["summary_json"])
        return None

    def fetch_stage2_summary(self, tender_id: str) -> dict:
        row = self.fetch("SELECT output_json FROM stage2_outputs WHERE tender_id = ?", tender_id)
        if row and row["output_json"]:
            return json.loads(row["output_json"])
        return None

    # ── Tender management helpers ──────────────────────────────────────────────

    def fetch_all_tenders(self, limit: int = 100) -> list:
        """Return all tenders ordered by newest first."""
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute(
                    "SELECT tender_id, created_at FROM stage1_outputs "
                    "ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                )
                return [dict(row) for row in cursor.fetchall()]
            except Exception as e:
                logger.error(f"[DB] fetch_all_tenders error: {e}")
                return []

    def fetch_pipeline_status(self, tender_id: str) -> dict:
        """Return {stage_1: bool, ..., stage_13: bool} for a tender."""
        stage_tables = {
            1: "stage1_outputs", 2: "stage2_outputs", 3: "stage3_outputs",
            4: "stage4_outputs",  5: "stage5_outputs",  6: "stage6_outputs",
            7: "stage7_outputs",  8: "stage8_outputs",  9: "stage9_outputs",
            10: "stage10_outputs", 11: "stage11_outputs", 12: "stage12_outputs",
            13: "stage13_outputs",
        }
        return {
            f"stage_{n}": self.stage_exists(table, tender_id)
            for n, table in stage_tables.items()
        }

    def fetch_stage_output(self, tender_id: str, stage_num: int):
        """Return the stored output dict for one stage, or None."""
        column_map = {
            1:  ("stage1_outputs",  "summary_json"),
            2:  ("stage2_outputs",  "output_json"),
            3:  ("stage3_outputs",  "output_json"),
            4:  ("stage4_outputs",  "output_json"),
            5:  ("stage5_outputs",  "changes_json"),
            6:  ("stage6_outputs",  "plan_json"),
            7:  ("stage7_outputs",  "tq_json"),
            8:  ("stage8_outputs",  "report_json"),
            9:  ("stage9_outputs",  "score_json"),
            10: ("stage10_outputs", "score_json"),
            11: ("stage11_outputs", "report_json"),
            12: ("stage12_outputs", "report_json"),
            13: ("stage13_outputs", "summary_json"),
        }
        if stage_num not in column_map:
            return None
        table, col = column_map[stage_num]
        row = self.fetch(f"SELECT {col} FROM {table} WHERE tender_id = ?", tender_id)
        if row and row.get(col):
            try:
                return json.loads(row[col])
            except Exception:
                return row[col]
        return None

    def fetch_stage3_summary(self, tender_id: str) -> dict:
        row = self.fetch("SELECT output_json FROM stage3_outputs WHERE tender_id = ?", tender_id)
        if row and row["output_json"]:
            return json.loads(row["output_json"])
        return None

    def fetch_stage5_patched_summary(self, tender_id: str) -> dict:
        row = self.fetch("SELECT updated_summary_json FROM stage5_outputs WHERE tender_id = ?", tender_id)
        if row and row["updated_summary_json"]:
            return json.loads(row["updated_summary_json"])
        return None

    def fetch_stage6_plan(self, tender_id: str) -> dict:
        row = self.fetch("SELECT plan_json FROM stage6_outputs WHERE tender_id = ?", tender_id)
        if row and row["plan_json"]:
            return json.loads(row["plan_json"])
        return None

    def save_stage7_output(self, tender_id: str, tq_json: dict, pq_json: dict) -> bool:
        return self.execute(
            "UPDATE stage7_outputs SET tq_json = ?, pq_json = ? WHERE tender_id = ?",
            [json.dumps(tq_json), json.dumps(pq_json), tender_id],
        )

    # ── User management (Phase 8) ─────────────────────────────────────────────

    def create_user(
        self,
        user_id: str,
        username: str,
        email: str,
        hashed_password: str,
        role: str,
    ) -> bool:
        return self.execute(
            "INSERT INTO users (id, username, email, hashed_password, role) VALUES (?, ?, ?, ?, ?)",
            [user_id, username, email or None, hashed_password, role],
        )

    def get_user_by_username(self, username: str) -> dict | None:
        return self.fetch("SELECT * FROM users WHERE username = ?", [username])

    def get_user_by_id(self, user_id: str) -> dict | None:
        return self.fetch("SELECT * FROM users WHERE id = ?", [user_id])

    def list_users(self) -> list:
        with self._lock:
            try:
                cursor = self.conn.cursor()
                cursor.execute(
                    "SELECT id, username, email, role, is_active, created_at "
                    "FROM users ORDER BY created_at ASC"
                )
                return [dict(row) for row in cursor.fetchall()]
            except Exception as e:
                logger.error(f"[DB] list_users error: {e}")
                return []

    def count_users(self) -> int:
        row = self.fetch("SELECT COUNT(*) AS n FROM users", [])
        return row["n"] if row else 0

    def update_user_role(self, user_id: str, role: str) -> bool:
        return self.execute("UPDATE users SET role = ? WHERE id = ?", [role, user_id])

    def deactivate_user(self, user_id: str) -> bool:
        return self.execute("UPDATE users SET is_active = 0 WHERE id = ?", [user_id])

    def save_json_output(self, tender_id: str, stage_name: str, data: dict) -> bool:
        """Write stage output as JSON to outputs/{tender_id}/{stage_name}.json."""
        safe_tid   = _sanitize_path_component(tender_id)
        safe_stage = _sanitize_path_component(stage_name)
        try:
            folder = os.path.join("outputs", safe_tid)
            os.makedirs(folder, exist_ok=True)
            file_path = os.path.join(folder, f"{safe_stage}.json")
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, default=str)
            logger.info(f"[DB] JSON output saved: {file_path}")
            return True
        except Exception as e:
            logger.error(f"[DB] Failed to save JSON output: {e}")
            return False


# Singleton instance
db = Database()
