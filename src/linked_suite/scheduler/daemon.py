"""Continuous automated scheduler daemon combining Gmail polling & LinkedIn publishing."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from apscheduler.schedulers.blocking import BlockingScheduler

from linked_suite.config import Settings
from linked_suite.linkedin.factory import create_publisher
from linked_suite.models import PublishResult, ScheduledPostRecord
from linked_suite.scheduler.pipeline import IngestionPipeline
from linked_suite.storage.db import Database

logger = logging.getLogger(__name__)


class SuiteDaemon:
    """Runs periodic Gmail sync and due-post LinkedIn publishing jobs."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        dry_run: bool = False,
    ) -> None:
        self.settings = settings
        self.db = db
        self.dry_run = dry_run
        self.pipeline = IngestionPipeline(settings=settings, db=db)

    def publish_post(self, post: ScheduledPostRecord) -> PublishResult:
        """Publish a single scheduled post and update its database status."""
        publisher = create_publisher(self.settings, dry_run=self.dry_run)
        if not self.dry_run:
            self.db.mark_publishing(post.id)

        try:
            result = publisher.publish(post)
        except Exception as exc:
            result = PublishResult(
                success=False,
                dry_run=self.dry_run,
                backend=publisher.name,
                error=str(exc),
            )

        if self.dry_run:
            logger.info("[DRY-RUN] Post #%d (%s): %s", post.id, post.title[:50], result.message)
            return result

        if result.success:
            self.db.mark_published(
                post_id=post.id,
                post_url=result.post_url,
                first_comment_posted=result.first_comment_posted,
            )
            logger.info("Published post #%d -> %s", post.id, result.post_url or "(no URL)")
        else:
            backoff_minutes = 15 * (2**post.retry_count)
            next_retry = (datetime.now(timezone.utc) + timedelta(minutes=backoff_minutes)).isoformat()
            self.db.mark_failed(
                post_id=post.id,
                error=result.error or "Unknown publishing error",
                max_retries=self.settings.max_publish_retries,
                next_retry_iso=next_retry,
            )
            logger.error("Failed publishing post #%d: %s", post.id, result.error)
        return result

    def publish_due_posts(self) -> list[tuple[int, PublishResult]]:
        """Check for all due scheduled posts and publish them sequentially."""
        due = self.db.get_due_posts()
        if not due:
            return []
        logger.info("Found %d due post(s) ready to publish.", len(due))
        outcomes: list[tuple[int, PublishResult]] = []
        for post in due:
            res = self.publish_post(post)
            outcomes.append((post.id, res))
        return outcomes

    def run_sync_job(self) -> None:
        logger.info("Running scheduled Gmail sync job...")
        summary = self.pipeline.sync(dry_run=self.dry_run)
        logger.info(
            "Gmail sync finished: processed=%d emails, scheduled=%d posts, duplicates=%d, media=%d",
            summary.emails_processed,
            summary.posts_scheduled,
            summary.posts_skipped_duplicate,
            summary.media_files_saved,
        )

    def run_forever(self, poll_minutes: Optional[int] = None, sync_on_start: bool = True) -> None:
        """Start the blocking APScheduler daemon."""
        interval = poll_minutes or self.settings.poll_interval_minutes
        scheduler = BlockingScheduler(timezone=self.settings.schedule_timezone)

        scheduler.add_job(
            self.run_sync_job,
            trigger="interval",
            minutes=max(1, interval),
            id="gmail_sync_job",
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            self.publish_due_posts,
            trigger="interval",
            seconds=60,
            id="linkedin_publish_job",
            max_instances=1,
            coalesce=True,
        )

        if sync_on_start:
            self.run_sync_job()
            self.publish_due_posts()

        logger.info(
            "linked-suite daemon started (Gmail poll every %d min, LinkedIn check every 60s, tz=%s)",
            interval,
            self.settings.schedule_timezone,
        )
        try:
            scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            logger.info("linked-suite daemon stopped gracefully.")
