"""SQLite (WAL mode) store-and-forward buffer for telemetry and gateway events."""

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("GatewayInfrastructure")


class OfflineBufferRepository:
    """
    SQLite database repository configured with Write-Ahead Logging (WAL) mode.
    Guarantees thread-safe access and zero data loss during network disconnection.
    """

    def __init__(self, db_file: Path):
        self.db_file = Path(db_file)
        self.lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_file, timeout=30.0)
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self):
        with self.lock:
            conn = self._connect()
            try:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS telemetry_buffer (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        payload TEXT NOT NULL,
                        timestamp REAL NOT NULL,
                        synced INTEGER DEFAULT 0
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS event_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        message TEXT NOT NULL,
                        meta_json TEXT,
                        timestamp REAL NOT NULL
                    )
                """)
                conn.commit()
            finally:
                conn.close()

    def insert(self, payload: dict, synced: int = 0):
        with self.lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO telemetry_buffer (payload, timestamp, synced) VALUES (?, ?, ?)",
                    (json.dumps(payload), time.time(), int(synced)),
                )
                conn.commit()
            finally:
                conn.close()

    def insert_event(
        self,
        category: str,
        severity: str,
        message: str,
        meta: Optional[Dict[str, Any]] = None,
        timestamp: Optional[float] = None,
    ):
        ts = float(timestamp if timestamp is not None else time.time())
        meta_str = json.dumps(meta) if meta is not None else None
        with self.lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO event_log (category, severity, message, meta_json, timestamp) VALUES (?, ?, ?, ?, ?)",
                    (str(category), str(severity), str(message), meta_str, ts),
                )
                conn.commit()
            finally:
                conn.close()

    def fetch_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit)))
        with self.lock:
            conn = self._connect()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, category, severity, message, meta_json, timestamp FROM event_log ORDER BY id DESC LIMIT ?",
                    (safe_limit,),
                )
                rows = cursor.fetchall()
                result: List[Dict[str, Any]] = []
                for r_id, cat, sev, msg, meta_raw, ts in rows:
                    meta_obj: Optional[Dict[str, Any]] = None
                    if meta_raw:
                        try:
                            meta_obj = json.loads(meta_raw)
                        except Exception:
                            meta_obj = None
                    result.append({
                        "id": r_id,
                        "category": cat,
                        "severity": sev,
                        "message": msg,
                        "meta": meta_obj,
                        "timestamp": ts,
                    })
                return result
            finally:
                conn.close()

    def fetch_unsynced(self, limit: int = 50) -> List[Tuple[int, str]]:
        with self.lock:
            conn = self._connect()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, payload FROM telemetry_buffer WHERE synced = 0 ORDER BY id ASC LIMIT ?",
                    (limit,),
                )
                return cursor.fetchall()
            finally:
                conn.close()

    def mark_synced(self, record_ids: List[int]):
        if not record_ids:
            return
        with self.lock:
            conn = self._connect()
            try:
                placeholders = ",".join("?" * len(record_ids))
                conn.execute(
                    f"UPDATE telemetry_buffer SET synced = 1 WHERE id IN ({placeholders})",
                    record_ids,
                )
                conn.commit()
            finally:
                conn.close()

    def count_unsynced(self) -> int:
        with self.lock:
            conn = self._connect()
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM telemetry_buffer WHERE synced = 0")
                row = cursor.fetchone()
                return row[0] if row else 0
            except Exception:
                return 0
            finally:
                conn.close()

    def purge_synced(self, older_than_days: float = 7.0) -> int:
        cutoff_time = time.time() - (older_than_days * 86400.0)
        with self.lock:
            conn = self._connect()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "DELETE FROM telemetry_buffer WHERE synced = 1 AND timestamp < ?",
                    (cutoff_time,),
                )
                deleted = cursor.rowcount
                conn.commit()
                return deleted
            except Exception:
                return 0
            finally:
                conn.close()
