"""Core data models for linked-suite."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field


class PostStatus(str, Enum):
    SCHEDULED = "scheduled"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"
    DRAFT = "draft"
    CANCELLED = "cancelled"


class AttachMode(str, Enum):
    AUTO = "auto"
    IMAGE = "image"
    DOCUMENT = "document"
    TEXT_ONLY = "text_only"


class AttachmentData(BaseModel):
    """Represents a raw email attachment before/after saving to disk."""

    filename: str
    content_type: str = "application/octet-stream"
    size: int = 0
    content_id: str = ""
    content_disposition: str = ""
    kind: str = "other"  # image | video | pdf | text | markdown | other
    saved_path: Optional[str] = None
    payload: bytes = Field(default=b"", exclude=True)


class RawEmail(BaseModel):
    """Normalized representation of an email fetched via IMAP."""

    uid: str
    message_id: str = ""
    folder: str = "INBOX"
    sender: str
    subject: str = ""
    date: Optional[datetime] = None
    date_str: str = ""
    text: str = ""
    html: str = ""
    attachments: list[AttachmentData] = Field(default_factory=list)


class ExtractedPost(BaseModel):
    """A single LinkedIn post extracted from an email (with its media & first comment)."""

    post_index: int = 1
    title: str = ""
    content: str
    first_comment: str = ""
    hashtags: list[str] = Field(default_factory=list)
    media_paths: list[str] = Field(default_factory=list)
    document_path: Optional[str] = None
    attach_mode: AttachMode = AttachMode.AUTO
    content_hash: str = ""
    source_pattern: str = "generic"


class SenderRecord(BaseModel):
    """Monitored Gmail sender record stored in SQLite."""

    email: str
    name: str = ""
    enabled: bool = True
    notes: str = ""
    added_at: str = ""


class ProcessedEmailRecord(BaseModel):
    """Audit record of a processed Gmail email."""

    id: int
    uid: str
    message_id: str = ""
    folder: str = "INBOX"
    sender: str
    subject: str = ""
    email_date: str = ""
    pattern_detected: str = ""
    posts_extracted: int = 0
    processed_at: str = ""


class SyncRunRecord(BaseModel):
    """Audit record of a Gmail ingestion sync run."""

    id: int
    started_at: str
    finished_at: str
    emails_processed: int = 0
    posts_scheduled: int = 0
    posts_skipped_duplicate: int = 0
    media_files_saved: int = 0
    errors: list[str] = Field(default_factory=list)


class ScheduledPostRecord(BaseModel):
    """Persisted post in the scheduling queue."""

    id: int
    email_record_id: Optional[int] = None
    sender: str
    subject: str = ""
    post_index: int = 1
    title: str = ""
    content: str
    first_comment: str = ""
    hashtags: list[str] = Field(default_factory=list)
    media_paths: list[str] = Field(default_factory=list)
    document_path: Optional[str] = None
    attach_mode: AttachMode = AttachMode.AUTO
    content_hash: str = ""
    source_pattern: str = ""
    status: PostStatus = PostStatus.SCHEDULED
    scheduled_at: str = ""
    published_at: Optional[str] = None
    linkedin_post_url: Optional[str] = None
    first_comment_posted: bool = False
    retry_count: int = 0
    last_error: str = ""
    created_at: str = ""
    updated_at: str = ""

    def existing_media_files(self) -> list[Path]:
        return [Path(p) for p in self.media_paths if p and Path(p).exists()]

    def existing_document_file(self) -> Optional[Path]:
        if self.document_path and Path(self.document_path).exists():
            return Path(self.document_path)
        return None


class PublishResult(BaseModel):
    """Outcome of a single LinkedIn publishing attempt."""

    success: bool
    post_url: Optional[str] = None
    first_comment_posted: bool = False
    dry_run: bool = False
    backend: str = "playwright"
    message: str = ""
    error: str = ""
    screenshot_path: Optional[str] = None


class SyncSummary(BaseModel):
    """Summary of a Gmail ingestion & scheduling cycle."""

    folders_scanned: list[str] = Field(default_factory=list)
    senders_queried: list[str] = Field(default_factory=list)
    emails_fetched: int = 0
    emails_skipped_processed: int = 0
    emails_processed: int = 0
    posts_extracted: int = 0
    posts_scheduled: int = 0
    posts_skipped_duplicate: int = 0
    media_files_saved: int = 0
    errors: list[str] = Field(default_factory=list)
