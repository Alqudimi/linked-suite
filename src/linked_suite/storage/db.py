"""SQLite database storage for monitored senders, settings, processed emails, and scheduled LinkedIn posts."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional

from linked_suite.models import (
    AttachMode,
    ExtractedPost,
    PostStatus,
    ProcessedEmailRecord,
    RawEmail,
    ScheduledPostRecord,
    SenderRecord,
    SyncRunRecord,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS senders (
    email TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    added_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processed_emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT NOT NULL,
    message_id TEXT NOT NULL DEFAULT '',
    folder TEXT NOT NULL DEFAULT 'INBOX',
    sender TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    email_date TEXT NOT NULL DEFAULT '',
    pattern_detected TEXT NOT NULL DEFAULT '',
    posts_extracted INTEGER NOT NULL DEFAULT 0,
    processed_at TEXT NOT NULL,
    UNIQUE(folder, uid)
);

CREATE TABLE IF NOT EXISTS scheduled_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email_record_id INTEGER,
    sender TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    post_index INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    first_comment TEXT NOT NULL DEFAULT '',
    hashtags TEXT NOT NULL DEFAULT '[]',
    media_paths TEXT NOT NULL DEFAULT '[]',
    document_path TEXT,
    attach_mode TEXT NOT NULL DEFAULT 'auto',
    content_hash TEXT NOT NULL,
    source_pattern TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'scheduled',
    scheduled_at TEXT NOT NULL,
    published_at TEXT,
    linkedin_post_url TEXT,
    first_comment_posted INTEGER NOT NULL DEFAULT 0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(email_record_id) REFERENCES processed_emails(id)
);

CREATE INDEX IF NOT EXISTS idx_posts_status_sched ON scheduled_posts(status, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_posts_content_hash ON scheduled_posts(content_hash);
CREATE INDEX IF NOT EXISTS idx_emails_folder_uid ON processed_emails(folder, uid);

CREATE TABLE IF NOT EXISTS sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    emails_processed INTEGER NOT NULL DEFAULT 0,
    posts_scheduled INTEGER NOT NULL DEFAULT 0,
    posts_skipped_duplicate INTEGER NOT NULL DEFAULT 0,
    media_files_saved INTEGER NOT NULL DEFAULT 0,
    errors TEXT NOT NULL DEFAULT '[]'
);
"""


class Database:
    """Thread-safe lightweight SQLite repository for linked-suite."""

    def __init__(self, db_path: str | Path, seed_senders: Optional[Iterable[str]] = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        if seed_senders:
            self.seed_default_senders(seed_senders)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # Safe forward migration for existing DBs created before attach_mode column existed
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(scheduled_posts)").fetchall()}
            if "attach_mode" not in cols:
                conn.execute(
                    "ALTER TABLE scheduled_posts ADD COLUMN attach_mode TEXT NOT NULL DEFAULT 'auto'"
                )

    # ------------------------------------------------------------------
    # Persistent runtime settings
    # ------------------------------------------------------------------
    def get_all_settings(self) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
        return {r["key"]: r["value"] for r in rows}

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key.strip(), str(value), now),
            )

    def delete_setting(self, key: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM app_settings WHERE key = ?", (key.strip(),))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Senders management
    # ------------------------------------------------------------------
    def seed_default_senders(self, senders: Iterable[str]) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            for s in senders:
                email = (s or "").strip().lower()
                if not email:
                    continue
                conn.execute(
                    """
                    INSERT OR IGNORE INTO senders (email, name, enabled, notes, added_at)
                    VALUES (?, '', 1, 'Default sender', ?)
                    """,
                    (email, now),
                )

    def add_sender(self, email: str, name: str = "", notes: str = "", enabled: bool = True) -> SenderRecord:
        clean_email = email.strip().lower()
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO senders (email, name, enabled, notes, added_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    name = CASE WHEN excluded.name != '' THEN excluded.name ELSE senders.name END,
                    notes = CASE WHEN excluded.notes != '' THEN excluded.notes ELSE senders.notes END,
                    enabled = excluded.enabled
                """,
                (clean_email, name.strip(), int(enabled), notes.strip(), now),
            )
            row = conn.execute("SELECT * FROM senders WHERE email = ?", (clean_email,)).fetchone()
        return self._row_to_sender(row)

    def remove_sender(self, email: str) -> bool:
        clean_email = email.strip().lower()
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM senders WHERE email = ?", (clean_email,))
            return cur.rowcount > 0

    def set_sender_enabled(self, email: str, enabled: bool) -> bool:
        clean_email = email.strip().lower()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE senders SET enabled = ? WHERE email = ?", (int(enabled), clean_email)
            )
            return cur.rowcount > 0

    def list_senders(self, enabled_only: bool = False) -> list[SenderRecord]:
        sql = "SELECT * FROM senders"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY added_at ASC, email ASC"
        with self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._row_to_sender(r) for r in rows]

    @staticmethod
    def _row_to_sender(row: sqlite3.Row) -> SenderRecord:
        return SenderRecord(
            email=row["email"],
            name=row["name"],
            enabled=bool(row["enabled"]),
            notes=row["notes"],
            added_at=row["added_at"],
        )

    # ------------------------------------------------------------------
    # Processed emails tracking (idempotency)
    # ------------------------------------------------------------------
    def get_processed_uids_by_folder(self) -> dict[str, set[str]]:
        mapping: dict[str, set[str]] = {}
        with self._connect() as conn:
            for row in conn.execute("SELECT folder, uid FROM processed_emails"):
                mapping.setdefault(row["folder"], set()).add(str(row["uid"]))
        return mapping

    def is_email_processed(self, folder: str, uid: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM processed_emails WHERE folder = ? AND uid = ?",
                (folder, str(uid)),
            ).fetchone()
            return row is not None

    def record_processed_email(
        self, raw_email: RawEmail, pattern_detected: str, posts_extracted: int
    ) -> int:
        now = _utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR REPLACE INTO processed_emails
                (uid, message_id, folder, sender, subject, email_date, pattern_detected, posts_extracted, processed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(raw_email.uid),
                    raw_email.message_id,
                    raw_email.folder,
                    raw_email.sender.lower(),
                    raw_email.subject,
                    raw_email.date_str,
                    pattern_detected,
                    posts_extracted,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def list_processed_emails(self, limit: int = 50) -> list[ProcessedEmailRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM processed_emails ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            ProcessedEmailRecord(
                id=int(r["id"]),
                uid=str(r["uid"]),
                message_id=r["message_id"],
                folder=r["folder"],
                sender=r["sender"],
                subject=r["subject"],
                email_date=r["email_date"],
                pattern_detected=r["pattern_detected"],
                posts_extracted=int(r["posts_extracted"]),
                processed_at=r["processed_at"],
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Scheduled posts queue
    # ------------------------------------------------------------------
    def has_content_hash(self, content_hash: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM scheduled_posts WHERE content_hash = ? AND status != 'cancelled'",
                (content_hash,),
            ).fetchone()
            return row is not None

    def add_scheduled_post(
        self,
        post: ExtractedPost,
        sender: str,
        subject: str,
        scheduled_at: str,
        email_record_id: Optional[int] = None,
        status: PostStatus = PostStatus.SCHEDULED,
    ) -> ScheduledPostRecord:
        now = _utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO scheduled_posts (
                    email_record_id, sender, subject, post_index, title, content,
                    first_comment, hashtags, media_paths, document_path, attach_mode,
                    content_hash, source_pattern, status, scheduled_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    email_record_id,
                    sender.lower(),
                    subject,
                    post.post_index,
                    post.title,
                    post.content,
                    post.first_comment,
                    json.dumps(post.hashtags, ensure_ascii=False),
                    json.dumps(post.media_paths, ensure_ascii=False),
                    post.document_path,
                    post.attach_mode.value,
                    post.content_hash,
                    post.source_pattern,
                    status.value,
                    scheduled_at,
                    now,
                    now,
                ),
            )
            post_id = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM scheduled_posts WHERE id = ?", (post_id,)).fetchone()
        return self._row_to_post(row)

    def get_post(self, post_id: int) -> Optional[ScheduledPostRecord]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM scheduled_posts WHERE id = ?", (post_id,)).fetchone()
        return self._row_to_post(row) if row else None

    def list_posts(
        self,
        status: Optional[PostStatus | str] = None,
        sender: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 200,
    ) -> list[ScheduledPostRecord]:
        clauses: list[str] = []
        params: list = []
        if status:
            st = status.value if isinstance(status, PostStatus) else str(status)
            clauses.append("status = ?")
            params.append(st)
        if sender:
            clauses.append("sender = ?")
            params.append(sender.strip().lower())
        if search and search.strip():
            q = f"%{search.strip()}%"
            clauses.append("(title LIKE ? OR content LIKE ? OR subject LIKE ?)")
            params.extend([q, q, q])
        sql = "SELECT * FROM scheduled_posts"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY scheduled_at ASC, id ASC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_post(r) for r in rows]

    def get_scheduled_timestamps(self) -> list[str]:
        """Return ISO timestamps of active scheduled posts for collision-free slot allocation."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT scheduled_at FROM scheduled_posts WHERE status IN ('scheduled', 'publishing') ORDER BY scheduled_at ASC"
            ).fetchall()
        return [r["scheduled_at"] for r in rows]

    def get_due_posts(self, now_iso: Optional[str] = None) -> list[ScheduledPostRecord]:
        """Return posts with status='scheduled' whose scheduled_at <= now."""
        cutoff = now_iso or _utc_now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM scheduled_posts
                WHERE status = 'scheduled' AND scheduled_at <= ?
                ORDER BY scheduled_at ASC, id ASC
                """,
                (cutoff,),
            ).fetchall()
        return [self._row_to_post(r) for r in rows]

    def update_post_content(
        self,
        post_id: int,
        content: Optional[str] = None,
        first_comment: Optional[str] = None,
        title: Optional[str] = None,
        scheduled_at: Optional[str] = None,
        status: Optional[PostStatus] = None,
        attach_mode: Optional[AttachMode] = None,
        reset_retries: bool = False,
    ) -> Optional[ScheduledPostRecord]:
        updates: list[str] = []
        params: list = []
        if content is not None:
            updates.append("content = ?")
            params.append(content)
        if first_comment is not None:
            updates.append("first_comment = ?")
            params.append(first_comment)
        if title is not None:
            updates.append("title = ?")
            params.append(title)
        if scheduled_at is not None:
            updates.append("scheduled_at = ?")
            params.append(scheduled_at)
        if status is not None:
            updates.append("status = ?")
            params.append(status.value)
        if attach_mode is not None:
            updates.append("attach_mode = ?")
            params.append(attach_mode.value)
        if reset_retries:
            updates.append("retry_count = 0")
            updates.append("last_error = ''")
        if not updates:
            return self.get_post(post_id)

        updates.append("updated_at = ?")
        params.append(_utc_now_iso())
        params.append(post_id)

        with self._connect() as conn:
            conn.execute(f"UPDATE scheduled_posts SET {', '.join(updates)} WHERE id = ?", params)
            row = conn.execute("SELECT * FROM scheduled_posts WHERE id = ?", (post_id,)).fetchone()
        return self._row_to_post(row) if row else None

    def update_post_media(
        self,
        post_id: int,
        media_paths: Optional[list[str]] = None,
        document_path: Optional[str] = None,
        clear_document: bool = False,
    ) -> Optional[ScheduledPostRecord]:
        updates: list[str] = []
        params: list = []
        if media_paths is not None:
            updates.append("media_paths = ?")
            params.append(json.dumps(media_paths, ensure_ascii=False))
        if clear_document:
            updates.append("document_path = NULL")
        elif document_path is not None:
            updates.append("document_path = ?")
            params.append(document_path)
        if not updates:
            return self.get_post(post_id)
        updates.append("updated_at = ?")
        params.append(_utc_now_iso())
        params.append(post_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE scheduled_posts SET {', '.join(updates)} WHERE id = ?", params)
            row = conn.execute("SELECT * FROM scheduled_posts WHERE id = ?", (post_id,)).fetchone()
        return self._row_to_post(row) if row else None

    def mark_publishing(self, post_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE scheduled_posts SET status = ?, updated_at = ? WHERE id = ?",
                (PostStatus.PUBLISHING.value, _utc_now_iso(), post_id),
            )

    def mark_published(
        self,
        post_id: int,
        post_url: Optional[str] = None,
        first_comment_posted: bool = False,
    ) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE scheduled_posts
                SET status = ?, published_at = ?, linkedin_post_url = ?,
                    first_comment_posted = ?, last_error = '', updated_at = ?
                WHERE id = ?
                """,
                (
                    PostStatus.PUBLISHED.value,
                    now,
                    post_url,
                    int(first_comment_posted),
                    now,
                    post_id,
                ),
            )

    def mark_failed(
        self,
        post_id: int,
        error: str,
        max_retries: int = 3,
        next_retry_iso: Optional[str] = None,
    ) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT retry_count FROM scheduled_posts WHERE id = ?", (post_id,)
            ).fetchone()
            retries = (int(row["retry_count"]) if row else 0) + 1
            if retries < max_retries and next_retry_iso:
                new_status = PostStatus.SCHEDULED.value
                conn.execute(
                    """
                    UPDATE scheduled_posts
                    SET status = ?, retry_count = ?, last_error = ?, scheduled_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_status, retries, error[:1000], next_retry_iso, now, post_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE scheduled_posts
                    SET status = ?, retry_count = ?, last_error = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (PostStatus.FAILED.value, retries, error[:1000], now, post_id),
                )

    def delete_post(self, post_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM scheduled_posts WHERE id = ?", (post_id,))
            return cur.rowcount > 0

    def get_stats(self) -> dict[str, int]:
        with self._connect() as conn:
            total_senders = conn.execute("SELECT COUNT(*) FROM senders WHERE enabled = 1").fetchone()[0]
            total_emails = conn.execute("SELECT COUNT(*) FROM processed_emails").fetchone()[0]
            counts = {s.value: 0 for s in PostStatus}
            for row in conn.execute("SELECT status, COUNT(*) as c FROM scheduled_posts GROUP BY status"):
                counts[row["status"]] = int(row["c"])
        return {
            "enabled_senders": int(total_senders),
            "processed_emails": int(total_emails),
            "total_posts": sum(counts.values()),
            **counts,
        }

    def record_sync_run(
        self,
        started_at: str,
        emails_processed: int,
        posts_scheduled: int,
        posts_skipped_duplicate: int,
        media_files_saved: int,
        errors: list[str],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_runs
                (started_at, finished_at, emails_processed, posts_scheduled, posts_skipped_duplicate, media_files_saved, errors)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    started_at,
                    _utc_now_iso(),
                    emails_processed,
                    posts_scheduled,
                    posts_skipped_duplicate,
                    media_files_saved,
                    json.dumps(errors, ensure_ascii=False),
                ),
            )

    def list_sync_runs(self, limit: int = 30) -> list[SyncRunRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sync_runs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            SyncRunRecord(
                id=int(r["id"]),
                started_at=r["started_at"],
                finished_at=r["finished_at"],
                emails_processed=int(r["emails_processed"]),
                posts_scheduled=int(r["posts_scheduled"]),
                posts_skipped_duplicate=int(r["posts_skipped_duplicate"]),
                media_files_saved=int(r["media_files_saved"]),
                errors=json.loads(r["errors"] or "[]"),
            )
            for r in rows
        ]

    @staticmethod
    def _row_to_post(row: sqlite3.Row) -> ScheduledPostRecord:
        attach_mode_raw = row["attach_mode"] if "attach_mode" in row.keys() else "auto"
        try:
            attach_mode = AttachMode(attach_mode_raw)
        except ValueError:
            attach_mode = AttachMode.AUTO
        return ScheduledPostRecord(
            id=int(row["id"]),
            email_record_id=row["email_record_id"],
            sender=row["sender"],
            subject=row["subject"],
            post_index=int(row["post_index"]),
            title=row["title"],
            content=row["content"],
            first_comment=row["first_comment"],
            hashtags=json.loads(row["hashtags"] or "[]"),
            media_paths=json.loads(row["media_paths"] or "[]"),
            document_path=row["document_path"],
            attach_mode=attach_mode,
            content_hash=row["content_hash"],
            source_pattern=row["source_pattern"],
            status=PostStatus(row["status"]),
            scheduled_at=row["scheduled_at"],
            published_at=row["published_at"],
            linkedin_post_url=row["linkedin_post_url"],
            first_comment_posted=bool(row["first_comment_posted"]),
            retry_count=int(row["retry_count"]),
            last_error=row["last_error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
