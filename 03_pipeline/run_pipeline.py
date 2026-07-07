"""
datapulse-portfolio / 03_pipeline / run_pipeline.py
=====================================================
Pipeline orchestrator — runs the full ETL in one command:
  Extract → Transform → Load

Usage:
  python run_pipeline.py                       # process today's events
  python run_pipeline.py --date 2024-11-15     # process a specific date
  python run_pipeline.py --dry-run             # transform only, skip DB load
  python run_pipeline.py --all                 # process all available dates

This script is the entry point for:
  - Manual runs during development
  - Cron jobs / scheduled pipelines in production
  - CI/CD smoke tests (--dry-run)
"""

import argparse
import logging
import sys
from datetime import date, datetime, timezone
from pathlib import Path

# Add current directory to Python path
sys.path.insert(0, str(Path(__file__).parent))

from extract import extract, list_available_dates
from transform import transform
from load import load

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pipeline runner
# ---------------------------------------------------------------------------

def run_for_date(target_date: date, dry_run: bool = False) -> dict:
    """
    Run the full ETL pipeline for a single date.

    Returns:
        Summary dict with event counts and load results.
    """
    log.info(f"=== PIPELINE START | date={target_date} | dry_run={dry_run} ===")
    summary = {"date": target_date.isoformat(), "status": "pending"}

    # ---- EXTRACT ----
    try:
        raw_events = extract(target_date)
        summary["extracted"] = len(raw_events)
        log.info(f"Extracted {len(raw_events)} raw events")
    except FileNotFoundError as exc:
        log.error(str(exc))
        summary["status"] = "error"
        summary["error"]  = str(exc)
        return summary

    if not raw_events:
        log.warning("No events to process — pipeline complete with 0 rows.")
        summary["status"] = "empty"
        return summary

    # ---- TRANSFORM ----
    transformed = transform(raw_events)
    summary["transformed"] = {
        name: len(df) for name, df in transformed.items()
    }

    if dry_run:
        log.info("Dry-run mode: skipping database load.")
        summary["status"] = "dry_run_ok"
        return summary

    # ---- LOAD ----
    try:
        load_results = load(transformed)
        summary["loaded"] = load_results
        summary["status"] = "ok"
    except Exception as exc:
        log.error(f"Load failed: {exc}")
        summary["status"] = "load_error"
        summary["error"]  = str(exc)

    log.info(f"=== PIPELINE END | status={summary['status']} ===")
    return summary


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Datapulse ETL Pipeline — Extract, Transform, Load"
    )
    parser.add_argument(
        "--date",
        type=lambda s: date.fromisoformat(s),
        default=None,
        help="Target date (YYYY-MM-DD). Defaults to today.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Process all available raw files.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run Extract + Transform only. Skip DB load.",
    )
    args = parser.parse_args()

    if args.all:
        available = list_available_dates()
        if not available:
            print("No raw event files found. Generate some first.")
            raise SystemExit(1)
        log.info(f"Processing {len(available)} date(s): {[d.isoformat() for d in available]}")
        for d in available:
            summary = run_for_date(d, dry_run=args.dry_run)
            _print_summary(summary)
    else:
        target = args.date or datetime.now(timezone.utc).date()
        summary = run_for_date(target, dry_run=args.dry_run)
        _print_summary(summary)


def _print_summary(summary: dict) -> None:
    """Print a formatted pipeline run summary."""
    status = summary.get("status", "unknown")
    icon   = "[OK]" if status in ("ok", "dry_run_ok") else "[!!]"

    print(f"""
{icon} Pipeline run — {summary['date']}
    Status     : {status}
    Extracted  : {summary.get('extracted', 'n/a')} events
    Transformed: {summary.get('transformed', {})}
    Loaded     : {summary.get('loaded', 'skipped (dry-run)' if 'dry' in status else 'n/a')}
    Error      : {summary.get('error', 'none')}
""")


if __name__ == "__main__":
    main()
