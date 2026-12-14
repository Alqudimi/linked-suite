"""Continuous automated scheduler daemon combining Gmail polling & LinkedIn publishing.

Supports both blocking CLI execution (`run_forever`) and non-blocking background execution
(`start_background` / `stop_background`) for integration inside the FastAPI Web Dashboard.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from apscheduler.schedulers.background import BackgroundScheduler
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
        self._bg_scheduler: Optional[BackgroundScheduler] = None

    def _build_pipeline(self) -> IngestionPipeline:
        # Refresh persisted runtime settings before every sync cycle
        self.settings.apply_overrides(self.db.get_all_settings())
        return IngestionPipeline(settings=self.settings, db=self.db)

    def publish_post(self, post: ScheduledPostRecord) -> PublishResult:
        """Publish a single scheduled post and update its database status."""
        self.settings.apply_overrides(self.db.get_all_settings())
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
        summary = self._build_pipeline().sync(dry_run=self.dry_run)
        logger.info(
            "Gmail sync finished: processed=%d emails, scheduled=%d posts, duplicates=%d, media=%d",
            summary.emails_processed,
            summary.posts_scheduled,
            summary.posts_skipped_duplicate,
            summary.media_files_saved,
        )

    def _register_jobs(self, scheduler, poll_minutes: int) -> None:
        scheduler.add_job(
            self.run_sync_job,
            trigger="interval",
            minutes=max(1, poll_minutes),
            id="gmail_sync_job",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        scheduler.add_job(
            self.publish_due_posts,
            trigger="interval",
            seconds=60,
            id="linkedin_publish_job",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )

    def start_background(self, poll_minutes: Optional[int] = None) -> dict[str, Any]:
        """Start the non-blocking background scheduler (used by Web Dashboard)."""
        self.settings.apply_overrides(self.db.get_all_settings())
        interval = poll_minutes or self.settings.poll_interval_minutes
        if self._bg_scheduler and self._bg_scheduler.running:
            return self.status()
        self._bg_scheduler = BackgroundScheduler(timezone=self.settings.schedule_timezone)
        self._register_jobs(self._bg_scheduler, interval)
        self._bg_scheduler.start()
        logger.info("Background scheduler started (poll every %d min)", interval)
        return self.status()

    def stop_background(self) -> dict[str, Any]:
        """Stop the non-blocking background scheduler."""
        if self._bg_scheduler and self._bg_scheduler.running:
            self._bg_scheduler.shutdown(wait=False)
            logger.info("Background scheduler stopped.")
        self._bg_scheduler = None
        return self.status()

    def status(self) -> dict[str, Any]:
        """Return live status and next run times for the background scheduler."""
        running = bool(self._bg_scheduler and self._bg_scheduler.running)
        next_sync = None
        next_publish = None
        if running and self._bg_scheduler:
            sync_job = self._bg_scheduler.get_job("gmail_sync_job")
            pub_job = self._bg_scheduler.get_job("linkedin_publish_job")
            if sync_job and sync_job.next_run_time:
                next_sync = sync_job.next_run_time.isoformat()
            if pub_job and pub_job.next_run_time:
                next_publish = pub_job.next_run_time.isoformat()
        return {
            "running": running,
            "dry_run": self.dry_run,
            "poll_interval_minutes": self.settings.poll_interval_minutes,
            "next_sync": next_sync,
            "next_publish_check": next_publish,
        }

    def run_forever(self, poll_minutes: Optional[int] = None, sync_on_start: bool = True) -> None:
        """Start the blocking APScheduler daemon."""
        self.settings.apply_overrides(self.db.get_all_settings())
        interval = poll_minutes or self.settings.poll_interval_minutes
        scheduler = BlockingScheduler(timezone=self.settings.schedule_timezone)
        self._register_jobs(scheduler, interval)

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
