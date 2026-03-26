"""Persistent event log - schrijft gebeurtenissen naar een CSV bestand op disk."""

import csv
import os
import threading
from datetime import datetime

LOG_FIELDS = ["timestamp", "relay_id", "relay_name", "event", "is_test"]


class EventLog:
    """Schrijft en leest alarm events van/naar een CSV bestand."""

    def __init__(self, log_dir: str, max_read: int = 200):
        os.makedirs(log_dir, exist_ok=True)
        self._log_dir = log_dir
        self._max_read = max_read
        self._lock = threading.Lock()

    def _log_path(self, date: datetime | None = None) -> str:
        d = date or datetime.now()
        return os.path.join(self._log_dir, f"events_{d.strftime('%Y-%m')}.csv")

    def write(self, relay_id: str, relay_name: str, event: str, is_test: bool = False) -> dict:
        now = datetime.now()
        row = {
            "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
            "relay_id": relay_id,
            "relay_name": relay_name,
            "event": event,
            "is_test": "1" if is_test else "0",
        }
        path = self._log_path(now)
        with self._lock:
            write_header = not os.path.exists(path)
            with open(path, "a", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=LOG_FIELDS)
                if write_header:
                    writer.writeheader()
                writer.writerow(row)
        return row

    def read_recent(self, count: int | None = None) -> list[dict]:
        """Leest de meest recente events (nieuwste eerst)."""
        limit = count or self._max_read
        rows: list[dict] = []
        # Zoek alle log bestanden, nieuwste eerst
        if not os.path.isdir(self._log_dir):
            return rows
        files = sorted(
            [f for f in os.listdir(self._log_dir) if f.startswith("events_") and f.endswith(".csv")],
            reverse=True,
        )
        for fname in files:
            path = os.path.join(self._log_dir, fname)
            with self._lock:
                with open(path, newline="") as f:
                    reader = csv.DictReader(f)
                    file_rows = list(reader)
            rows.extend(reversed(file_rows))
            if len(rows) >= limit:
                break
        return rows[:limit]
