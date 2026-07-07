"""
datapulse-portfolio / 03_pipeline / extract.py
===============================================
Reads raw JSONL event files from the collector landing zone (02_collector/raw_events/)
and returns a list of raw event dictionaries, ready for transformation.

Design principle (same as a real ELT/ETL):
  - Read only files from a given date (default = today)
  - Never modify the source files (immutable landing zone)
  - Report extraction stats for observability
"""

import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)

# Path to the collector raw output directory (relative to this script)
RAW_DIR = Path(__file__).parent.parent / "02_collector" / "raw_events"


def extract(target_date: date | None = None) -> list[dict]:
    """
    Load all events from a given date's JSONL file.

    Args:
        target_date: The date to extract. Defaults to today (UTC).

    Returns:
        A list of raw event dicts, exactly as written by the collector.

    Raises:
        FileNotFoundError: If no raw file exists for the given date.
    """
    if target_date is None:
        target_date = datetime.now(timezone.utc).date()

    filepath = RAW_DIR / f"events_{target_date.isoformat()}.jsonl"

    if not filepath.exists():
        raise FileNotFoundError(
            f"No raw event file found for {target_date}: {filepath}\n"
            "Run the event generator first: python 01_simulator/event_generator.py"
        )

    events: list[dict] = []
    errors: int = 0

    with open(filepath, encoding="utf-8") as f:
        for line_num, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as exc:
                log.warning(f"Line {line_num}: invalid JSON — skipped ({exc})")
                errors += 1

    log.info(
        f"[EXTRACT] {target_date} | file={filepath.name} | "
        f"loaded={len(events)} | errors={errors}"
    )
    return events


def list_available_dates() -> list[date]:
    """Return all dates for which raw event files exist, sorted ascending."""
    files = sorted(RAW_DIR.glob("events_*.jsonl"))
    dates = []
    for f in files:
        try:
            # filename format: events_YYYY-MM-DD.jsonl
            date_str = f.stem.replace("events_", "")
            dates.append(date.fromisoformat(date_str))
        except ValueError:
            continue
    return dates


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    available = list_available_dates()
    print(f"Available raw files: {[d.isoformat() for d in available]}")
    if available:
        events = extract(available[-1])
        by_type = {}
        for e in events:
            by_type[e["event_name"]] = by_type.get(e["event_name"], 0) + 1
        print(f"Event breakdown: {by_type}")
        print(f"Total: {len(events)} events")
