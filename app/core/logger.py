import logging
import logging.handlers
import sys
import os
import threading
from contextvars import ContextVar

# Correlation ID injected per pipeline run — readable from any logger
_run_id: ContextVar[str] = ContextVar("run_id", default="-")

_handler_lock = threading.Lock()
_LOG_DIR = "logs"


def set_run_id(run_id: str) -> None:
    """Set a correlation ID for the current pipeline run (call once per run)."""
    _run_id.set(run_id)


def get_run_id() -> str:
    return _run_id.get()


class _RunIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.run_id = _run_id.get()
        return True


def get_logger(name: str) -> logging.Logger:
    from app.core.config import settings

    logger = logging.getLogger(name)

    with _handler_lock:
        if logger.handlers:
            return logger

        logger.setLevel(logging.DEBUG if settings.DEBUG else logging.INFO)
        logger.addFilter(_RunIdFilter())

        fmt = "[%(asctime)s] %(levelname)s | %(run_id)s | %(name)s | %(message)s"
        datefmt = "%Y-%m-%d %H:%M:%S"
        formatter = logging.Formatter(fmt, datefmt=datefmt)

        # Console handler
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(formatter)
        logger.addHandler(console)

        # Rotating file handler (10 MB per file, keep 5)
        try:
            os.makedirs(_LOG_DIR, exist_ok=True)
            file_handler = logging.handlers.RotatingFileHandler(
                os.path.join(_LOG_DIR, "bms.log"),
                maxBytes=10 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except OSError:
            pass  # Non-fatal if log directory can't be created

        logger.propagate = False

    return logger
