"""Tests for SQLite storage, default senders seeding, deduplication, and collision-free SlotAllocator."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from linked_suite.config import DEFAULT_SENDERS, Settings
from linked_suite.models import AttachmentData, PostStatus, RawEmail
from linked_suite.scheduler.pipeline import IngestionPipeline
from linked_suite.scheduler.slot_allocator import SlotAllocator, parse_iso_utc
from linked_suite.storage.db import Database


class _FakeFetcher:
    def __init__(self, emails: list[RawEmail]) -> None:
        self.emails = emails

    def fetch_from_senders(self, senders, folders=None, skip_uids_by_folder=None, **kwargs):
        skip = skip_uids_by_folder or {}
        allowed = {s.lower() for s in senders}
        out = []
        for e in self.emails:
            if e.sender.lower() not in allowed:
                continue
            if str(e.uid) in skip.get(e.folder, set()):
                continue
            out.append(e)
        return out


def test_default_senders_seeded_and_crud(tmp_path: Path):
    db = Database(tmp_path / "suite.db", seed_senders=DEFAULT_SENDERS)
    senders = [s.email for s in db.list_senders(enabled_only=True)]
    assert "unionprogrammers3@gmail.com" in senders
    assert "devtlaks@gmail.com" in senders

    db.add_sender("custom@example.com", name="Custom Author")
    assert len(db.list_senders(enabled_only=True)) == 3

    db.set_sender_enabled("custom@example.com", False)
    assert len(db.list_senders(enabled_only=True)) == 2

    assert db.remove_sender("custom@example.com") is True
    assert len(db.list_senders()) == 2


def test_slot_allocator_respects_gap_and_daily_cap():
    allocator = SlotAllocator(
        posting_times=["09:00", "14:00", "19:30"],
        timezone_name="Asia/Riyadh",
        min_gap_minutes=180,
        max_posts_per_day=2,
    )
    now = datetime(2026, 12, 15, 5, 0, tzinfo=timezone.utc)  # 08:00 Asia/Riyadh
    slots = allocator.allocate_next_slots(count=4, now=now)
    assert len(slots) == 4
    dts = [parse_iso_utc(s) for s in slots]
    # Strictly increasing and at least 180 minutes apart
    for a, b in zip(dts, dts[1:]):
        assert (b - a).total_seconds() >= 180 * 60
    # Max 2 posts per day -> spans 2 days
    days = {d.date() for d in dts}
    assert len(days) == 2


def test_pipeline_deduplicates_resends_and_tracks_processed_uids(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path,
        database_path=tmp_path / "suite.db",
        media_dir=tmp_path / "media",
        linkedin_session_path=tmp_path / "session.json",
    )
    settings.ensure_dirs()
    db = Database(settings.database_path, seed_senders=DEFAULT_SENDERS)

    # Two emails with identical post body (simulating devtlaks resend UIDs 4654 & 4660)
    body = (
        "إرشادات النشر اليدوي: ارفق image.png\n"
        "انشر نص المنشور أدناه، ووضع رابط المصدر في أول تعليق: https://example.com\n"
        "— — — — — — — — —\n"
        "منشور تجريبي كامل عن مشروع تسعيرة مفتوح المصدر #اليمن #OpenSource"
    )
    e1 = RawEmail(
        uid="101",
        folder="INBOX",
        sender="devtlaks@gmail.com",
        subject="Post A",
        text=body,
        attachments=[AttachmentData(filename="image.png", kind="image", saved_path=str(tmp_path / "a.png"))],
    )
    e2 = RawEmail(
        uid="102",
        folder="INBOX",
        sender="devtlaks@gmail.com",
        subject="Post A (إعادة إرسال)",
        text=body,
        attachments=[AttachmentData(filename="image.png", kind="image", saved_path=str(tmp_path / "b.png"))],
    )

    pipeline = IngestionPipeline(settings=settings, db=db, fetcher=_FakeFetcher([e1, e2]))
    s1 = pipeline.sync()
    assert s1.emails_processed == 2
    assert s1.posts_extracted == 2
    assert s1.posts_scheduled == 1
    assert s1.posts_skipped_duplicate == 1

    # Second run skips both already-processed UIDs
    s2 = pipeline.sync()
    assert s2.emails_fetched == 0
    assert s2.posts_scheduled == 0

    posts = db.list_posts(status=PostStatus.SCHEDULED)
    assert len(posts) == 1
    assert posts[0].first_comment == "https://example.com"
