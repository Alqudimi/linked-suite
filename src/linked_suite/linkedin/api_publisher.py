"""Official LinkedIn REST API publisher (optional backend when OAuth token is provided)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import httpx

from linked_suite.config import Settings
from linked_suite.linkedin.base import BaseLinkedInPublisher
from linked_suite.models import PublishResult, ScheduledPostRecord

logger = logging.getLogger(__name__)

LINKEDIN_API_BASE = "https://api.linkedin.com"
LINKEDIN_VERSION = "202411"


class ApiLinkedInPublisher(BaseLinkedInPublisher):
    """Publishes LinkedIn posts via the official LinkedIn REST API (OAuth 2.0 Bearer token)."""

    name = "api"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.token = settings.linkedin_access_token
        self.person_urn = settings.linkedin_person_urn

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "X-Restli-Protocol-Version": "2.0.0",
            "LinkedIn-Version": LINKEDIN_VERSION,
            "Content-Type": "application/json",
        }

    def verify_session(self) -> tuple[bool, str]:
        if not self.token:
            return False, "Missing LINKEDIN_ACCESS_TOKEN."
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.get(
                    f"{LINKEDIN_API_BASE}/v2/userinfo",
                    headers={"Authorization": f"Bearer {self.token}"},
                )
            if resp.status_code == 200:
                info = resp.json()
                return True, f"LinkedIn API token valid for {info.get('name', info.get('sub', 'user'))}"
            return False, f"LinkedIn API returned HTTP {resp.status_code}: {resp.text[:200]}"
        except Exception as exc:
            return False, f"LinkedIn API error: {exc}"

    def _upload_image(self, client: httpx.Client, path: Path) -> Optional[str]:
        init_resp = client.post(
            f"{LINKEDIN_API_BASE}/rest/images?action=initializeUpload",
            headers=self._headers(),
            json={"initializeUploadRequest": {"owner": self.person_urn}},
        )
        init_resp.raise_for_status()
        val = init_resp.json()["value"]
        upload_url = val["uploadUrl"]
        image_urn = val["image"]

        up_resp = client.put(
            upload_url,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/octet-stream"},
            content=path.read_bytes(),
        )
        up_resp.raise_for_status()
        return image_urn

    def _upload_document(self, client: httpx.Client, path: Path) -> Optional[str]:
        init_resp = client.post(
            f"{LINKEDIN_API_BASE}/rest/documents?action=initializeUpload",
            headers=self._headers(),
            json={"initializeUploadRequest": {"owner": self.person_urn}},
        )
        init_resp.raise_for_status()
        val = init_resp.json()["value"]
        upload_url = val["uploadUrl"]
        doc_urn = val["document"]

        up_resp = client.put(
            upload_url,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/pdf"},
            content=path.read_bytes(),
        )
        up_resp.raise_for_status()
        return doc_urn

    def publish(self, post: ScheduledPostRecord) -> PublishResult:
        if not self.token or not self.person_urn:
            return PublishResult(
                success=False,
                backend=self.name,
                error="Missing LINKEDIN_ACCESS_TOKEN or LINKEDIN_PERSON_URN.",
            )

        try:
            with httpx.Client(timeout=60.0) as client:
                body: dict = {
                    "author": self.person_urn,
                    "commentary": post.content,
                    "visibility": "PUBLIC",
                    "distribution": {
                        "feedDistribution": "MAIN_FEED",
                        "targetEntities": [],
                        "thirdPartyDistributionChannels": [],
                    },
                    "lifecycleState": "PUBLISHED",
                    "isReshareDisabledByAuthor": False,
                }

                from linked_suite.linkedin.playwright_publisher import _resolve_attachment_choice

                media_files, doc_file = _resolve_attachment_choice(post, self.settings.media_preference)

                if media_files:
                    img_urn = self._upload_image(client, media_files[0])
                    if img_urn:
                        body["content"] = {"media": {"id": img_urn, "title": post.title[:100] or "Image"}}
                elif doc_file:
                    doc_urn = self._upload_document(client, doc_file)
                    if doc_urn:
                        body["content"] = {"media": {"id": doc_urn, "title": post.title[:100] or "Document"}}

                resp = client.post(f"{LINKEDIN_API_BASE}/rest/posts", headers=self._headers(), json=body)
                resp.raise_for_status()
                post_urn = resp.headers.get("x-restli-id") or ""
                post_url = f"https://www.linkedin.com/feed/update/{post_urn}/" if post_urn else None

                comment_ok = False
                if self.settings.auto_first_comment and post.first_comment and post_urn:
                    c_resp = client.post(
                        f"{LINKEDIN_API_BASE}/rest/socialActions/{post_urn}/comments",
                        headers=self._headers(),
                        json={
                            "actor": self.person_urn,
                            "message": {"text": post.first_comment},
                        },
                    )
                    comment_ok = c_resp.status_code in {200, 201}

                return PublishResult(
                    success=True,
                    post_url=post_url,
                    first_comment_posted=comment_ok,
                    backend=self.name,
                    message="Published successfully via Official LinkedIn REST API.",
                )
        except Exception as exc:
            logger.exception("LinkedIn REST API publish failed for post #%d", post.id)
            return PublishResult(success=False, backend=self.name, error=str(exc))
