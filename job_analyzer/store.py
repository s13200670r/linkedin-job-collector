from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobStore:
    """Persistent local history used to avoid revisiting known LinkedIn postings."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    title TEXT,
                    company TEXT,
                    card_location TEXT,
                    status TEXT NOT NULL,
                    details_json TEXT,
                    search_query TEXT,
                    search_location TEXT,
                    first_seen_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    error TEXT
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS filtered_job_ids (
                    job_id TEXT PRIMARY KEY,
                    reason TEXT NOT NULL,
                    detected_language TEXT,
                    confidence REAL,
                    filtered_at TEXT NOT NULL
                )
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def seen_ids(self) -> set[str]:
        with self._connect() as db:
            job_ids = {row[0] for row in db.execute("SELECT job_id FROM jobs")}
            job_ids.update(row[0] for row in db.execute("SELECT job_id FROM filtered_job_ids"))
            return job_ids

    def save_card(self, job: dict, query: str, location: str) -> bool:
        now = _now()
        with self._connect() as db:
            cursor = db.execute("""
                INSERT OR IGNORE INTO jobs
                (job_id, url, title, company, card_location, status, search_query,
                 search_location, first_seen_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)
            """, (str(job["job_id"]), job["url"], job.get("title"), job.get("company"),
                  job.get("location"), query, location, now, now))
            return cursor.rowcount == 1

    def remember_previously_seen(self, job_id: str, url: str, query: str, location: str) -> None:
        now = _now()
        with self._connect() as db:
            db.execute("""
                INSERT OR IGNORE INTO jobs
                (job_id, url, status, search_query, search_location, first_seen_at, updated_at)
                VALUES (?, ?, 'previously_seen', ?, ?, ?, ?)
            """, (str(job_id), url, query, location, now, now))

    def save_details(self, job_id: str, details: dict) -> None:
        with self._connect() as db:
            db.execute("""
                UPDATE jobs SET status = 'collected', details_json = ?, updated_at = ?, error = NULL
                WHERE job_id = ?
            """, (json.dumps(details, ensure_ascii=False), _now(), str(job_id)))

    def mark_failed(self, job_id: str, error: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE jobs SET status = 'failed', updated_at = ?, error = ? WHERE job_id = ?",
                       (_now(), error[:2000], str(job_id)))

    def mark_filtered_by_language(self, job_id: str, language: str, confidence: float) -> None:
        now = _now()
        with self._connect() as db:
            db.execute("""
                INSERT OR REPLACE INTO filtered_job_ids
                (job_id, reason, detected_language, confidence, filtered_at)
                VALUES (?, 'non_english_or_uncertain', ?, ?, ?)
            """, (str(job_id), language, float(confidence), now))
            db.execute("DELETE FROM jobs WHERE job_id = ?", (str(job_id),))

    def _unfinished_jobs(self, status: str, query: str, location: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute("""
                SELECT job_id, url, title, company, card_location
                FROM jobs WHERE status = ? AND search_query = ? AND search_location = ?
                ORDER BY first_seen_at, rowid
            """, (status, query, location)).fetchall()
        return [{"job_id": row["job_id"], "url": row["url"], "title": row["title"],
                 "company": row["company"], "location": row["card_location"]} for row in rows]

    def pending_jobs(self, query: str, location: str) -> list[dict]:
        return self._unfinished_jobs("pending", query, location)

    def failed_jobs(self, query: str, location: str) -> list[dict]:
        return self._unfinished_jobs("failed", query, location)

    def all_jobs(self) -> list[dict]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM jobs ORDER BY first_seen_at, rowid").fetchall()
        result = []
        for row in rows:
            details = json.loads(row["details_json"]) if row["details_json"] else None
            result.append({
                "job_id": row["job_id"], "url": row["url"], "title": row["title"],
                "company": row["company"], "location": row["card_location"],
                "status": row["status"], "error": row["error"],
                "first_seen_at": row["first_seen_at"], "details": details,
            })
        return result
