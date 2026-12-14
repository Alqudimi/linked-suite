"""Factory selecting the active LinkedIn publishing backend."""

from __future__ import annotations

from linked_suite.config import Settings
from linked_suite.linkedin.api_publisher import ApiLinkedInPublisher
from linked_suite.linkedin.base import BaseLinkedInPublisher, DryRunPublisher
from linked_suite.linkedin.playwright_publisher import PlaywrightLinkedInPublisher


def create_publisher(
    settings: Settings,
    dry_run: bool = False,
    headless: bool | None = None,
) -> BaseLinkedInPublisher:
    """Create the appropriate LinkedIn publisher backend."""
    if dry_run or settings.linkedin_backend == "dry_run":
        return DryRunPublisher()

    if settings.linkedin_backend == "api":
        return ApiLinkedInPublisher(settings)

    if settings.linkedin_backend == "playwright":
        return PlaywrightLinkedInPublisher(settings, headless=headless)

    # Auto selection: prefer official API if configured, otherwise Playwright
    if settings.linkedin_access_token and settings.linkedin_person_urn:
        return ApiLinkedInPublisher(settings)
    return PlaywrightLinkedInPublisher(settings, headless=headless)
