"""
display.py — Terminal Display Helpers
========================================
Location: app/cli/display.py

Provides rich terminal output using only stdlib + tabulate.
No external UI dependencies required.
"""
import os
import json
from datetime import datetime

# ── Optional tabulate for tables ──────────────────────────────────────────────
try:
    from tabulate import tabulate
    TABULATE_AVAILABLE = True
except ImportError:
    TABULATE_AVAILABLE = False

# ── ANSI Colors ───────────────────────────────────────────────────────────────
class C:
    """ANSI color codes. Auto-disabled on unsupported terminals."""
    _eon = os.name != "nt" or os.environ.get("TERM") is not None
    RED    = "\033[91m"  if _eon else ""
    GREEN  = "\033[92m"  if _eon else ""
    YELLOW = "\033[93m"  if _eon else ""
    BLUE   = "\033[94m"  if _eon else ""
    CYAN   = "\033[96m"  if _eon else ""
    BOLD   = "\033[1m"   if _eon else ""
    DIM    = "\033[2m"   if _eon else ""
    RESET  = "\033[0m"   if _eon else ""

    @staticmethod
    def enable():
        """Force-enable ANSI codes (e.g., on Windows Terminal)."""
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
        except Exception:
            pass


def show_banner(stage_num: int, stage_name: str, tender_id: str):
    """Print a bold stage header banner."""
    C.enable()
    width = 62
    title = f"  STAGE {stage_num}: {stage_name.upper().replace('_', ' ')}  "
    print(f"\n{C.BOLD}{C.BLUE}{'━' * width}{C.RESET}")
    print(f"{C.BOLD}{C.BLUE}{title.center(width)}{C.RESET}")
    print(f"{C.DIM}  Tender: {tender_id}  |  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}{C.RESET}")
    print(f"{C.BOLD}{C.BLUE}{'━' * width}{C.RESET}\n")


def show_hitl_banner(task_type: str):
    """Print a prominent HITL gate banner."""
    width = 62
    label = f"  ⏸  HITL GATE: {task_type}  "
    print(f"\n{C.BOLD}{C.YELLOW}{'═' * width}{C.RESET}")
    print(f"{C.BOLD}{C.YELLOW}{label.center(width)}{C.RESET}")
    print(f"{C.BOLD}{C.YELLOW}{'═' * width}{C.RESET}\n")


def show_table(headers: list, rows: list, title: str = ""):
    """Print a formatted table using tabulate or fallback."""
    if title:
        print(f"\n{C.BOLD}{C.CYAN}{title}{C.RESET}")
        print(f"{C.DIM}{'─' * 60}{C.RESET}")

    if not rows:
        print(f"  {C.DIM}(No data){C.RESET}")
        return

    if TABULATE_AVAILABLE:
        print(tabulate(rows, headers=headers, tablefmt="simple", maxcolwidths=50))
    else:
        # Fallback: plain text
        col_w = max(20, 60 // max(len(headers), 1))
        header_line = " | ".join(str(h).ljust(col_w)[:col_w] for h in headers)
        print(header_line)
        print("-" * len(header_line))
        for row in rows:
            print(" | ".join(str(c).ljust(col_w)[:col_w] for c in row))
    print()


def show_success(message: str):
    print(f"\n{C.GREEN}{C.BOLD}✅  {message}{C.RESET}\n")


def show_error(message: str):
    print(f"\n{C.RED}{C.BOLD}❌  {message}{C.RESET}\n")


def show_warning(message: str):
    print(f"\n{C.YELLOW}⚠️   {message}{C.RESET}")


def show_info(message: str):
    print(f"{C.CYAN}ℹ   {message}{C.RESET}")


def show_pipeline_summary(results: dict):
    """Print compact pipeline execution summary."""
    print(f"\n{C.BOLD}{'━' * 62}{C.RESET}")
    print(f"{C.BOLD}  PIPELINE SUMMARY{C.RESET}")
    print(f"{'─' * 62}")
    for stage, result in results.items():
        if isinstance(result, dict):
            status = result.get("status", "UNKNOWN")
            icon = "✅" if "COMPLETED" in status else ("⏸" if "HITL" in status else "❌")
            print(f"  {icon}  {stage.upper().replace('_', ' ')[:40]:<40} {status}")
    print(f"{'━' * 62}\n")


def confirm_prompt(message: str) -> bool:
    """Simple yes/no confirmation."""
    resp = input(f"{C.YELLOW}{message} [y/N]: {C.RESET}").strip().lower()
    return resp in ("y", "yes")
