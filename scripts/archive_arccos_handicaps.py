"""Copy new locally-rebuilt Arccos handicap snapshots into the repo archive.

Arccos retired /users/{u}/handicaps (HTTP 410, Nov 2026). Since then the puller
rebuilds ~/golf-data/_cache_raw/handicaps.json itself, one tour_summary
snapshot per sync. Unlike everything else in ~/golf-data, those rows can't be
re-downloaded, so run this after each sync to keep them in git.

Appends only rounds not already in any data/arccos_archive/handicaps_*.json
file; existing archive rows are never changed.

Usage:  python scripts/archive_arccos_handicaps.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from arccos.loader import ARCHIVE_DIR, DEFAULT_STORE  # noqa: E402

TARGET = ARCHIVE_DIR / "handicaps_snapshots.json"


def _rows(path: Path) -> list[dict]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return (raw.get("handicaps") or []) if isinstance(raw, dict) else []


def main() -> int:
    archived = {h.get("roundId") for p in ARCHIVE_DIR.glob("handicaps_*.json") for h in _rows(p)}
    new = [h for h in _rows(DEFAULT_STORE / "_cache_raw" / "handicaps.json")
           if h.get("roundId") not in archived]
    if not new:
        print("No new handicap snapshots to archive.")
        return 0
    rows = new + _rows(TARGET)  # newest first, matching the Arccos format
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps({"handicaps": rows}, indent=2), encoding="utf-8")
    print(f"Archived {len(new)} new snapshot(s) -> {TARGET.relative_to(REPO_ROOT)} "
          f"({len(rows)} total). Commit it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
