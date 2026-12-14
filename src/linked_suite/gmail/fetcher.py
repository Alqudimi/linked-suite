"""Gmail IMAP fetcher built on `imap-tools`.

Connects to Gmail over IMAP SSL, queries emails from configured senders
(defaulting to `unionprogrammers3@gmail.com` and `devtlaks@gmail.com`),
downloads images, videos, and document attachments to local storage,
and yields structured `RawEmail` objects ready for `EmailPostParser`.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Iterable, Optional

from imap_tools import AND, MailBox

from linked_suite.config import Settings
from linked_suite.gmail.text_utils import detect_file_kind, fix_mojibake, safe_filename
from linked_suite.models import AttachmentData, RawEmail

logger = logging.getLogger(__name__)


def _sender_slug(sender: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", (sender or "unknown").lower()).strip("_") or "unknown"


class GmailFetcher:
    """Fetches emails and downloads attachments from Gmail for configured senders."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _require_credentials(self) -> tuple[str, str]:
        if not self.settings.gmail_email or not self.settings.gmail_app_password:
            raise ValueError(
                "Missing Gmail credentials. Set EMAIL_APP and EMAIL_APP_PASSWORD in environment or .env."
            )
        return self.settings.gmail_email, self.settings.gmail_app_password

    def list_folders(self) -> list[str]:
        """List available IMAP folders/labels in the Gmail mailbox."""
        email_addr, app_pass = self._require_credentials()
        with MailBox(self.settings.imap_host, self.settings.imap_port).login(
            email_addr, app_pass
        ) as mailbox:
            return [f.name for f in mailbox.folder.list()]

    def fetch_from_senders(
        self,
        senders: Iterable[str],
        folders: Optional[list[str]] = None,
        skip_uids_by_folder: Optional[dict[str, set[str]]] = None,
        limit_per_sender: Optional[int] = None,
        download_media: bool = True,
        mark_seen: Optional[bool] = None,
    ) -> list[RawEmail]:
        """Fetch matching emails from Gmail and download attachments to `settings.media_dir`.

        Args:
            senders: Iterable of sender email addresses to query.
            folders: IMAP folders to scan (defaults to `settings.imap_folders`).
            skip_uids_by_folder: Optional map of `folder -> set(uid)` already processed in DB.
            limit_per_sender: Optional max emails to fetch per sender (newest first).
            download_media: Whether to save image/video/pdf attachments to disk.
            mark_seen: Override `settings.mark_emails_seen`.
        """
        email_addr, app_pass = self._require_credentials()
        sender_list = [s.strip().lower() for s in senders if s and s.strip()]
        if not sender_list:
            return []

        target_folders = folders or self.settings.imap_folders or ["INBOX"]
        skip_map = skip_uids_by_folder or {}
        should_mark_seen = self.settings.mark_emails_seen if mark_seen is None else mark_seen

        fetched: list[RawEmail] = []

        with MailBox(self.settings.imap_host, self.settings.imap_port).login(
            email_addr, app_pass
        ) as mailbox:
            available_folders = {f.name for f in mailbox.folder.list()}

            for folder in target_folders:
                if folder not in available_folders:
                    logger.warning("IMAP folder %r not found in mailbox; skipping.", folder)
                    continue

                mailbox.folder.set(folder)
                already_done = skip_map.get(folder, set())

                for sender in sender_list:
                    uids = mailbox.uids(AND(from_=sender))
                    # Sort newest UIDs first (numeric descending)
                    uids_sorted = sorted(
                        uids, key=lambda u: int(u) if str(u).isdigit() else 0, reverse=True
                    )
                    pending_uids = [u for u in uids_sorted if str(u) not in already_done]
                    if limit_per_sender is not None:
                        pending_uids = pending_uids[:limit_per_sender]

                    if not pending_uids:
                        continue

                    logger.info(
                        "Fetching %d new email(s) from %s in folder %r",
                        len(pending_uids),
                        sender,
                        folder,
                    )

                    # Fetch in small batches so memory stays bounded with large PNG/PDF attachments
                    batch_size = 5
                    for i in range(0, len(pending_uids), batch_size):
                        batch = pending_uids[i : i + batch_size]
                        for msg in mailbox.fetch(
                            AND(uid=",".join(batch)),
                            mark_seen=should_mark_seen,
                        ):
                            raw_email = self._convert_message(
                                msg=msg,
                                folder=folder,
                                fallback_sender=sender,
                                download_media=download_media,
                            )
                            fetched.append(raw_email)

        # Sort chronologically (oldest first) so scheduler queues them in natural order
        fetched.sort(key=lambda e: int(e.uid) if str(e.uid).isdigit() else 0)
        return fetched

    def _convert_message(
        self,
        msg,
        folder: str,
        fallback_sender: str,
        download_media: bool,
    ) -> RawEmail:
        sender = (msg.from_ or fallback_sender).strip().lower()
        uid = str(msg.uid)
        message_id = ""
        if msg.headers:
            mid_vals = msg.headers.get("message-id") or msg.headers.get("Message-ID") or ()
            if mid_vals:
                message_id = str(mid_vals[0]).strip()

        media_subdir = self.settings.media_dir / _sender_slug(sender) / uid
        if download_media and msg.attachments:
            media_subdir.mkdir(parents=True, exist_ok=True)

        attachments: list[AttachmentData] = []
        used_names: set[str] = set()

        for idx, att in enumerate(msg.attachments, start=1):
            payload = att.payload or b""
            kind = detect_file_kind(att.filename, payload, att.content_type)
            clean_name = safe_filename(att.filename, fallback=f"attachment_{idx}")
            if clean_name in used_names:
                stem = Path(clean_name).stem
                suffix = Path(clean_name).suffix
                clean_name = f"{stem}_{idx}{suffix}"
            used_names.add(clean_name)

            saved_path: Optional[str] = None
            if download_media and payload and kind in {"image", "video", "pdf", "text", "markdown"}:
                dest = media_subdir / clean_name
                dest.write_bytes(payload)
                saved_path = str(dest.resolve())

            attachments.append(
                AttachmentData(
                    filename=att.filename or clean_name,
                    content_type=att.content_type or "application/octet-stream",
                    size=len(payload),
                    content_id=att.content_id or "",
                    content_disposition=att.content_disposition or "",
                    kind=kind,
                    saved_path=saved_path,
                    payload=payload,
                )
            )

        return RawEmail(
            uid=uid,
            message_id=message_id,
            folder=folder,
            sender=sender,
            subject=fix_mojibake(msg.subject or ""),
            date=msg.date,
            date_str=msg.date_str or "",
            text=fix_mojibake(msg.text or ""),
            html=fix_mojibake(msg.html or ""),
            attachments=attachments,
        )
