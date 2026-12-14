"""Configuration loader for linked-suite.

Loads settings from environment variables and optional `.env` file while keeping
sensible, safe defaults (including the default monitored Gmail senders).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv

DEFAULT_SENDERS: tuple[str, ...] = (
    "unionprogrammers3@gmail.com",
    "devtlaks@gmail.com",
)

DEFAULT_POSTING_TIMES: tuple[str, ...] = ("09:00", "14:00", "19:30")


def _parse_csv(raw: str | None, default: tuple[str, ...]) -> list[str]:
    if not raw or not raw.strip():
        return list(default)
    items = [item.strip() for item in raw.split(",") if item.strip()]
    return items if items else list(default)


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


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
