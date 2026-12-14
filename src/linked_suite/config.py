"""Configuration loader for linked-suite.

Loads settings from environment variables, optional `.env` file, and optional
SQLite runtime overrides while keeping safe defaults (including default Gmail senders).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

DEFAULT_SENDERS: tuple[str, ...] = (
    "unionprogrammers3@gmail.com",
    "devtlaks@gmail.com",
)

DEFAULT_POSTING_TIMES: tuple[str, ...] = ("09:00", "14:00", "19:30")

MUTABLE_SETTING_KEYS: tuple[str, ...] = (
    "imap_folders",
    "mark_emails_seen",
    "schedule_timezone",
    "posting_times",
    "min_gap_minutes",
    "max_posts_per_day",
    "poll_interval_minutes",
    "max_publish_retries",
    "auto_first_comment",
    "media_preference",
    "linkedin_backend",
)


def _parse_csv(raw: str | None, default: tuple[str, ...]) -> list[str]:
    if not raw or not raw.strip():
        return list(default)
    items = [item.strip() for item in raw.split(",") if item.strip()]
    return items if items else list(default)


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    """Runtime settings for linked-suite."""

    # Gmail IMAP settings
    gmail_email: str = ""
    gmail_app_password: str = ""
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    imap_folders: list[str] = field(default_factory=lambda: ["INBOX"])
    mark_emails_seen: bool = False
    default_senders: list[str] = field(default_factory=lambda: list(DEFAULT_SENDERS))

    # LinkedIn settings
    linkedin_email: str = ""
    linkedin_password: str = ""
    linkedin_headless: bool = True
    linkedin_access_token: str = ""
    linkedin_person_urn: str = ""
    linkedin_backend: str = "auto"  # auto | playwright | api | dry_run
    auto_first_comment: bool = True
    media_preference: str = "auto"  # auto | image | document

    # Scheduling settings
    schedule_timezone: str = "Asia/Riyadh"
    posting_times: list[str] = field(default_factory=lambda: list(DEFAULT_POSTING_TIMES))
    min_gap_minutes: int = 180
    max_posts_per_day: int = 3
    poll_interval_minutes: int = 15
    max_publish_retries: int = 3

    # Storage paths
    data_dir: Path = field(default_factory=lambda: Path("data"))
    database_path: Path = field(default_factory=lambda: Path("data/linked_suite.db"))
    media_dir: Path = field(default_factory=lambda: Path("data/media"))
    linkedin_session_path: Path = field(default_factory=lambda: Path("data/linkedin_session.json"))

    # Web dashboard
    web_host: str = "0.0.0.0"
    web_port: int = 8080

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.linkedin_session_path.parent.mkdir(parents=True, exist_ok=True)

    def apply_overrides(self, overrides: dict[str, str]) -> None:
        """Apply persisted non-secret runtime overrides from SQLite."""
        if not overrides:
            return
        if "imap_folders" in overrides:
            self.imap_folders = _parse_csv(overrides["imap_folders"], ("INBOX",))
        if "mark_emails_seen" in overrides:
            self.mark_emails_seen = _parse_bool(overrides["mark_emails_seen"], self.mark_emails_seen)
        if "schedule_timezone" in overrides and overrides["schedule_timezone"].strip():
            self.schedule_timezone = overrides["schedule_timezone"].strip()
        if "posting_times" in overrides:
            self.posting_times = _parse_csv(overrides["posting_times"], DEFAULT_POSTING_TIMES)
        if "min_gap_minutes" in overrides:
            self.min_gap_minutes = max(1, int(overrides["min_gap_minutes"]))
        if "max_posts_per_day" in overrides:
            self.max_posts_per_day = max(1, int(overrides["max_posts_per_day"]))
        if "poll_interval_minutes" in overrides:
            self.poll_interval_minutes = max(1, int(overrides["poll_interval_minutes"]))
        if "max_publish_retries" in overrides:
            self.max_publish_retries = max(1, int(overrides["max_publish_retries"]))
        if "auto_first_comment" in overrides:
            self.auto_first_comment = _parse_bool(overrides["auto_first_comment"], self.auto_first_comment)
        if "media_preference" in overrides and overrides["media_preference"].strip():
            val = overrides["media_preference"].strip().lower()
            if val in {"auto", "image", "document"}:
                self.media_preference = val
        if "linkedin_backend" in overrides and overrides["linkedin_backend"].strip():
            val = overrides["linkedin_backend"].strip().lower()
            if val in {"auto", "playwright", "api", "dry_run"}:
                self.linkedin_backend = val

    def public_dict(self) -> dict[str, Any]:
        """Return safe non-secret configuration suitable for CLI/Web display."""
        return {
            "gmail_configured": bool(self.gmail_email and self.gmail_app_password),
            "gmail_email": self.gmail_email,
            "imap_host": self.imap_host,
            "imap_port": self.imap_port,
            "imap_folders": self.imap_folders,
            "mark_emails_seen": self.mark_emails_seen,
            "linkedin_configured": bool(
                (self.linkedin_email and self.linkedin_password)
                or (self.linkedin_access_token and self.linkedin_person_urn)
                or self.linkedin_session_path.exists()
            ),
            "linkedin_email": self.linkedin_email,
            "linkedin_backend": self.linkedin_backend,
            "auto_first_comment": self.auto_first_comment,
            "media_preference": self.media_preference,
            "schedule_timezone": self.schedule_timezone,
            "posting_times": self.posting_times,
            "min_gap_minutes": self.min_gap_minutes,
            "max_posts_per_day": self.max_posts_per_day,
            "poll_interval_minutes": self.poll_interval_minutes,
            "max_publish_retries": self.max_publish_retries,
        }


def load_settings(env_file: str | Path | None = None) -> Settings:
    """Load settings from `.env` (if present) and environment variables."""
    if env_file:
        load_dotenv(env_file, override=False)
    else:
        load_dotenv(override=False)

    data_dir = Path(os.getenv("DATA_DIR", "data"))
    db_path = Path(os.getenv("DATABASE_PATH", str(data_dir / "linked_suite.db")))
    media_dir = Path(os.getenv("MEDIA_DIR", str(data_dir / "media")))
    session_path = Path(
        os.getenv("LINKEDIN_SESSION_PATH", str(data_dir / "linkedin_session.json"))
    )

    gmail_email = (
        os.getenv("EMAIL_APP")
        or os.getenv("GMAIL_EMAIL")
        or os.getenv("IMAP_EMAIL")
        or ""
    ).strip()
    gmail_app_password = (
        os.getenv("EMAIL_APP_PASSWORD")
        or os.getenv("GMAIL_APP_PASSWORD")
        or os.getenv("IMAP_PASSWORD")
        or ""
    ).strip()

    senders = [s.lower() for s in _parse_csv(os.getenv("GMAIL_SENDERS"), DEFAULT_SENDERS)]
    folders = _parse_csv(os.getenv("IMAP_FOLDERS"), ("INBOX",))
    posting_times = _parse_csv(os.getenv("POSTING_TIMES"), DEFAULT_POSTING_TIMES)

    settings = Settings(
        gmail_email=gmail_email,
        gmail_app_password=gmail_app_password,
        imap_host=os.getenv("IMAP_HOST", "imap.gmail.com").strip(),
        imap_port=int(os.getenv("IMAP_PORT", "993")),
        imap_folders=folders,
        mark_emails_seen=_parse_bool(os.getenv("MARK_EMAILS_SEEN"), False),
        default_senders=senders,
        linkedin_email=os.getenv("LINKEDIN_EMAIL", "").strip(),
        linkedin_password=os.getenv("LINKEDIN_PASSWORD", "").strip(),
        linkedin_headless=_parse_bool(os.getenv("LINKEDIN_HEADLESS"), True),
        linkedin_access_token=os.getenv("LINKEDIN_ACCESS_TOKEN", "").strip(),
        linkedin_person_urn=os.getenv("LINKEDIN_PERSON_URN", "").strip(),
        linkedin_backend=os.getenv("LINKEDIN_BACKEND", "auto").strip().lower(),
        auto_first_comment=_parse_bool(os.getenv("AUTO_FIRST_COMMENT"), True),
        media_preference=os.getenv("MEDIA_PREFERENCE", "auto").strip().lower(),
        schedule_timezone=os.getenv("SCHEDULE_TIMEZONE", "Asia/Riyadh").strip(),
        posting_times=posting_times,
        min_gap_minutes=int(os.getenv("MIN_GAP_MINUTES", "180")),
        max_posts_per_day=int(os.getenv("MAX_POSTS_PER_DAY", "3")),
        poll_interval_minutes=int(os.getenv("POLL_INTERVAL_MINUTES", "15")),
        max_publish_retries=int(os.getenv("MAX_PUBLISH_RETRIES", "3")),
        data_dir=data_dir,
        database_path=db_path,
        media_dir=media_dir,
        linkedin_session_path=session_path,
        web_host=os.getenv("WEB_HOST", "0.0.0.0").strip(),
        web_port=int(os.getenv("WEB_PORT", "8080")),
    )
    settings.ensure_dirs()
    return settings
