"""Abstract LinkedIn publisher contract and DryRun publisher."""

from __future__ import annotations

from abc import ABC, abstractmethod

from linked_suite.models import PublishResult, ScheduledPostRecord


class LinkedInAuthError(RuntimeError):
    """Raised when LinkedIn authentication fails due to missing/invalid credentials."""


class LinkedInCheckpointError(LinkedInAuthError):
    """Raised when LinkedIn requires interactive human verification (2FA / security challenge)."""


class BaseLinkedInPublisher(ABC):
    """Abstract base interface for LinkedIn publishing backends."""

    name: str = "base"

    @abstractmethod
    def verify_session(self) -> tuple[bool, str]:
        """Verify credentials / session without publishing any post."""

    @abstractmethod
    def publish(self, post: ScheduledPostRecord) -> PublishResult:
        """Publish a scheduled post (with optional media/document and first comment)."""


class DryRunPublisher(BaseLinkedInPublisher):
    """Safe publisher that validates post content & local media files without touching LinkedIn."""

    name = "dry_run"

    def verify_session(self) -> tuple[bool, str]:
        return True, "Dry-run backend active (no network calls made)."

    def publish(self, post: ScheduledPostRecord) -> PublishResult:
        media = post.existing_media_files()
        doc = post.existing_document_file()
        missing_media = [p for p in post.media_paths if p not in {str(m) for m in media}]
        if missing_media:
            return PublishResult(
                success=False,
                dry_run=True,
                backend=self.name,
                error=f"Missing media file(s): {missing_media}",
            )
        summary = (
            f"Validated post #{post.id} ({len(post.content)} chars, "
            f"{len(media)} media file(s), doc={'yes' if doc else 'no'}, "
            f"attach_mode={post.attach_mode.value}, "
            f"first_comment={'yes' if post.first_comment else 'no'})"
        )
        return PublishResult(
            success=True,
            dry_run=True,
            backend=self.name,
            message=summary,
        )
