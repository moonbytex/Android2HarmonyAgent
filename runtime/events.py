"""Append-only event log for a research run."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def append_event(events_path: Path, event: str, **fields) -> dict:
    record = {"ts": utc_now(), "event": event}
    record.update({k: v for k, v in fields.items() if v is not None})
    events_path.parent.mkdir(parents=True, exist_ok=True)
    with open(events_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def iter_events(events_path: Path):
    if not events_path.exists():
        return
    with open(events_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def last_event(events_path: Path, event: Optional[str] = None) -> Optional[dict]:
    found = None
    for rec in iter_events(events_path):
        if event is None or rec.get("event") == event:
            found = rec
    return found
