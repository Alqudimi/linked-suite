"""End-to-end Gmail ingestion -> Smart Parsing -> Media Download -> Auto-Scheduling pipeline."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from linked_suite.config import Settings
from linked_suite.gmail.fetcher import GmailFetcher
from linked_suite.gmail.parser import EmailPostParser
from linked_suite.models import PostStatus, SyncSummary
from linked_suite.scheduler.slot_allocator import SlotAllocator
from linked_suite.storage.db import Database

logger = logging.getLogger(__name__)


class IngestionPipeline:
    """Orchestrates fetching emails from monitored senders, extracting posts & media, and scheduling them."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        fetcher: Optional[GmailFetcher] = None,
        parser: Optional[EmailPostParser] = None,
        allocator: Optional[SlotAllocator] = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.fetcher = fetcher or GmailFetcher(settings)
        self.parser = parser or EmailPostParser()
        self.allocator = allocator or SlotAllocator(
            posting_times=settings.posting_times,
            timezone_name=settings.schedule_timezone,
            min_gap_minutes=settings.min_gap_minutes,
            max_posts_per_day=settings.max_posts_per_day,
        )

    def sync(
        self,
        folders: Optional[list[str]] = None,
        senders_override: Optional[list[str]] = None,
        limit_per_sender: Optional[int] = None,
        allow_duplicates: bool = False,
        dry_run: bool = False,
        initial_status: PostStatus = PostStatus.SCHEDULED,
    ) -> SyncSummary:
        """Run one complete Gmail sync + smart parse + schedule cycle."""
        started_at = datetime.now(timezone.utc).isoformat()
        target_folders = folders or self.settings.imap_folders or ["INBOX"]

        if senders_override:
            sender_emails = [s.strip().lower() for s in senders_override if s and s.strip()]
        else:
            sender_emails = [s.email for s in self.db.list_senders(enabled_only=True)]

        summary = SyncSummary(
            folders_scanned=target_folders,
            senders_queried=sender_emails,
        )

        if not sender_emails:
            logger.warning("No enabled Gmail senders configured; nothing to sync.")
            return summary

        skip_uids = {} if dry_run else self.db.get_processed_uids_by_folder()

        try:
            raw_emails = self.fetcher.fetch_from_senders(
                senders=sender_emails,
                folders=target_folders,
                skip_uids_by_folder=skip_uids,
                limit_per_sender=limit_per_sender,
                download_media=not dry_run,
            )
        except Exception as exc:
            err = f"Gmail IMAP fetch failed: {exc}"
            logger.exception(err)
            summary.errors.append(err)
            return summary

        summary.emails_fetched = len(raw_emails)
        occupied_slots = list(self.db.get_scheduled_timestamps())

        for raw_email in raw_emails:
            try:
                saved_count = sum(1 for a in raw_email.attachments if a.saved_path)
                summary.media_files_saved += saved_count

                pattern, extracted_posts = self.parser.parse(raw_email)
                summary.posts_extracted += len(extracted_posts)

                email_rec_id: Optional[int] = None
                if not dry_run:
                    email_rec_id = self.db.record_processed_email(
                        raw_email=raw_email,
                        pattern_detected=pattern,
                        posts_extracted=len(extracted_posts),
                    )

                new_posts = []
                for post in extracted_posts:
                    if not allow_duplicates and self.db.has_content_hash(post.content_hash):
                        summary.posts_skipped_duplicate += 1
                        logger.info(
                            "Skipping duplicate post (hash=%s) from %s UID=%s",
                            post.content_hash[:10],
                            raw_email.sender,
                            raw_email.uid,
                        )
                        continue
                    new_posts.append(post)

                if new_posts:
                    slots = self.allocator.allocate_next_slots(
                        count=len(new_posts),
                        existing_utc_isos=occupied_slots,
                    )
                    for post, slot_iso in zip(new_posts, slots):
                        occupied_slots.append(slot_iso)
                        if not dry_run:
                            self.db.add_scheduled_post(
                                post=post,
                                sender=raw_email.sender,
                                subject=raw_email.subject,
                                scheduled_at=slot_iso,
                                email_record_id=email_rec_id,
                                status=initial_status,
                            )
                        summary.posts_scheduled += 1

                summary.emails_processed += 1
            except Exception as exc:
                err = f"Error processing UID={raw_email.uid} ({raw_email.sender}): {exc}"
                logger.exception(err)
                summary.errors.append(err)

        if not dry_run:
            self.db.record_sync_run(
                started_at=started_at,
                emails_processed=summary.emails_processed,
                posts_scheduled=summary.posts_scheduled,
                posts_skipped_duplicate=summary.posts_skipped_duplicate,
                media_files_saved=summary.media_files_saved,
                errors=summary.errors,
            )

        return summary
