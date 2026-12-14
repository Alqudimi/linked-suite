"""FastAPI Web Dashboard & REST API for managing senders, Gmail sync, settings, LinkedIn sessions, and scheduled posts."""

from __future__ import annotations

import hashlib
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from PIL import Image
from pydantic import BaseModel

from linked_suite import __version__
from linked_suite.config import MUTABLE_SETTING_KEYS, Settings, load_settings
from linked_suite.gmail.fetcher import GmailFetcher
from linked_suite.gmail.text_utils import (
    compute_content_hash,
    detect_file_kind,
    extract_hashtags,
    safe_filename,
)
from linked_suite.linkedin.factory import create_publisher
from linked_suite.linkedin.playwright_publisher import PlaywrightLinkedInPublisher
from linked_suite.models import AttachMode, ExtractedPost, PostStatus
from linked_suite.scheduler.daemon import SuiteDaemon
from linked_suite.scheduler.pipeline import IngestionPipeline
from linked_suite.scheduler.slot_allocator import SlotAllocator
from linked_suite.storage.db import Database

TEMPLATE_PATH = Path(__file__).parent / "templates" / "dashboard.html"


class SenderCreateRequest(BaseModel):
    email: str
    name: str = ""
    notes: str = ""


class PostUpdateRequest(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    first_comment: Optional[str] = None
    scheduled_at: Optional[str] = None
    status: Optional[PostStatus] = None
    attach_mode: Optional[AttachMode] = None


class SyncRequest(BaseModel):
    folders: Optional[list[str]] = None
    limit_per_sender: Optional[int] = None
    allow_duplicates: bool = False
    dry_run: bool = False


class CookieImportRequest(BaseModel):
    cookie: str


def _parse_user_datetime(raw: str, tz_name: str) -> str:
    """Convert an ISO or HTML datetime-local string into ISO-8601 UTC."""
    dt = datetime.fromisoformat(raw.strip().replace(" ", "T").replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(tz_name))
    return dt.astimezone(timezone.utc).isoformat()


def create_app(
    settings: Optional[Settings] = None,
    db: Optional[Database] = None,
    start_scheduler: bool = False,
    scheduler_dry_run: bool = False,
) -> FastAPI:
    """Create the FastAPI application instance with full REST API & RTL Dashboard."""
    cfg = settings or load_settings()
    database = db or Database(cfg.database_path, seed_senders=cfg.default_senders)
    cfg.apply_overrides(database.get_all_settings())
    media_root = cfg.media_dir.resolve()
    daemon = SuiteDaemon(settings=cfg, db=database, dry_run=scheduler_dry_run)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_scheduler:
            daemon.start_background()
        try:
            yield
        finally:
            daemon.stop_background()

    api = FastAPI(
        title="linked-suite API & Dashboard",
        version=__version__,
        description="Smart Gmail-to-LinkedIn content ingestion, media extraction, auto-scheduling & publishing suite.",
        lifespan=lifespan,
    )

    def _to_local_str(iso_utc: str) -> str:
        try:
            dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(ZoneInfo(cfg.schedule_timezone)).strftime("%Y-%m-%d %H:%M %Z")
        except Exception:
            return iso_utc

    def _to_local_input(iso_utc: str) -> str:
        try:
            dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(ZoneInfo(cfg.schedule_timezone)).strftime("%Y-%m-%dT%H:%M")
        except Exception:
            return ""

    def _to_media_url(path_str: Optional[str], thumb: bool = False) -> Optional[str]:
        if not path_str:
            return None
        try:
            rel = Path(path_str).resolve().relative_to(media_root)
            prefix = "/media-thumb" if thumb else "/media"
            return f"{prefix}/{rel.as_posix()}"
        except Exception:
            return None

    def _serialize_post(p) -> dict[str, Any]:
        d = p.model_dump()
        d["scheduled_at_local"] = _to_local_str(p.scheduled_at)
        d["scheduled_at_input"] = _to_local_input(p.scheduled_at)
        d["media_urls"] = [u for u in (_to_media_url(m) for m in p.media_paths) if u]
        media_items = []
        for idx, m in enumerate(p.media_paths):
            mp = Path(m)
            url = _to_media_url(m)
            if not url:
                continue
            size_kb = round(mp.stat().st_size / 1024, 1) if mp.exists() else 0
            media_items.append(
                {
                    "index": idx,
                    "name": mp.name,
                    "size_kb": size_kb,
                    "exists": mp.exists(),
                    "url": url,
                    "thumb_url": _to_media_url(m, thumb=True),
                }
            )
        d["media_items"] = media_items
        d["document_url"] = _to_media_url(p.document_path)
        doc_item = None
        if p.document_path and d["document_url"]:
            dp = Path(p.document_path)
            doc_item = {
                "name": dp.name,
                "size_kb": round(dp.stat().st_size / 1024, 1) if dp.exists() else 0,
                "exists": dp.exists(),
                "url": d["document_url"],
            }
        d["document_item"] = doc_item
        return d

    # ------------------------------------------------------------------
    # Dashboard HTML & Health
    # ------------------------------------------------------------------
    @api.get("/", response_class=HTMLResponse)
    def dashboard() -> str:
        html = TEMPLATE_PATH.read_text(encoding="utf-8")
        return html.replace("__VERSION__", __version__)

    @api.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__}

    @api.get("/api/stats")
    def get_stats() -> dict[str, int]:
        return database.get_stats()

    # ------------------------------------------------------------------
    # Senders CRUD
    # ------------------------------------------------------------------
    @api.get("/api/senders")
    def list_senders() -> list[dict[str, Any]]:
        return [s.model_dump() for s in database.list_senders()]

    @api.post("/api/senders")
    def add_sender(req: SenderCreateRequest) -> dict[str, Any]:
        if "@" not in req.email:
            raise HTTPException(status_code=400, detail="Invalid email address")
        return database.add_sender(req.email, name=req.name, notes=req.notes).model_dump()

    @api.patch("/api/senders/{email}")
    def toggle_sender(email: str, enabled: bool = Query(...)) -> dict[str, Any]:
        if not database.set_sender_enabled(email, enabled):
            raise HTTPException(status_code=404, detail="Sender not found")
        return {"email": email, "enabled": enabled}

    @api.delete("/api/senders/{email}")
    def delete_sender(email: str) -> dict[str, str]:
        if not database.remove_sender(email):
            raise HTTPException(status_code=404, detail="Sender not found")
        return {"deleted": email}

    # ------------------------------------------------------------------
    # Gmail Sync, Folders & Processed Emails
    # ------------------------------------------------------------------
    @api.get("/api/folders")
    def list_gmail_folders() -> list[str]:
        try:
            return GmailFetcher(cfg).list_folders()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Gmail IMAP error: {exc}") from exc

    @api.post("/api/sync")
    def trigger_sync(req: SyncRequest) -> dict[str, Any]:
        cfg.apply_overrides(database.get_all_settings())
        pipeline = IngestionPipeline(settings=cfg, db=database)
        summary = pipeline.sync(
            folders=req.folders,
            limit_per_sender=req.limit_per_sender,
            allow_duplicates=req.allow_duplicates,
            dry_run=req.dry_run,
        )
        return summary.model_dump()

    @api.get("/api/emails")
    def list_processed_emails(limit: int = 50) -> list[dict[str, Any]]:
        return [e.model_dump() for e in database.list_processed_emails(limit=limit)]

    @api.get("/api/sync-runs")
    def list_sync_runs(limit: int = 30) -> list[dict[str, Any]]:
        return [r.model_dump() for r in database.list_sync_runs(limit=limit)]

    # ------------------------------------------------------------------
    # Posts Queue CRUD, Manual Create, Retry & Publish
    # ------------------------------------------------------------------
    @api.get("/api/posts")
    def list_posts(
        status: Optional[str] = None,
        sender: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 150,
    ) -> list[dict[str, Any]]:
        posts = database.list_posts(status=status, sender=sender, search=search, limit=limit)
        return [_serialize_post(p) for p in posts]

    @api.post("/api/posts")
    async def create_manual_post(
        content: str = Form(...),
        title: str = Form(""),
        first_comment: str = Form(""),
        scheduled_at: str = Form(""),
        attach_mode: str = Form("auto"),
        file: Optional[UploadFile] = File(None),
    ) -> dict[str, Any]:
        cfg.apply_overrides(database.get_all_settings())
        cleaned = content.strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="Post content cannot be empty")

        media_paths: list[str] = []
        document_path: Optional[str] = None
        if file and file.filename:
            payload = await file.read()
            if payload:
                kind = detect_file_kind(file.filename, payload, file.content_type or "")
                manual_dir = cfg.media_dir / "manual"
                manual_dir.mkdir(parents=True, exist_ok=True)
                ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                dest = manual_dir / f"{ts}_{safe_filename(file.filename)}"
                dest.write_bytes(payload)
                if kind == "pdf":
                    document_path = str(dest.resolve())
                else:
                    media_paths.append(str(dest.resolve()))

        if scheduled_at.strip():
            try:
                slot_iso = _parse_user_datetime(scheduled_at, cfg.schedule_timezone)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid scheduled_at: {exc}") from exc
        else:
            allocator = SlotAllocator(
                posting_times=cfg.posting_times,
                timezone_name=cfg.schedule_timezone,
                min_gap_minutes=cfg.min_gap_minutes,
                max_posts_per_day=cfg.max_posts_per_day,
            )
            slots = allocator.allocate_next_slots(1, existing_utc_isos=database.get_scheduled_timestamps())
            slot_iso = slots[0]

        try:
            mode = AttachMode(attach_mode)
        except ValueError:
            mode = AttachMode.AUTO

        post_obj = ExtractedPost(
            post_index=1,
            title=title.strip() or cleaned.splitlines()[0][:60],
            content=cleaned,
            first_comment=first_comment.strip(),
            hashtags=extract_hashtags(cleaned),
            media_paths=media_paths,
            document_path=document_path,
            attach_mode=mode,
            content_hash=compute_content_hash(cleaned),
            source_pattern="manual",
        )
        saved = database.add_scheduled_post(
            post=post_obj,
            sender="manual@local",
            subject=title.strip() or "Manual Post",
            scheduled_at=slot_iso,
        )
        return _serialize_post(saved)

    @api.get("/api/posts/{post_id}")
    def get_post(post_id: int) -> dict[str, Any]:
        p = database.get_post(post_id)
        if not p:
            raise HTTPException(status_code=404, detail="Post not found")
        return _serialize_post(p)

    @api.patch("/api/posts/{post_id}")
    def update_post(post_id: int, req: PostUpdateRequest) -> dict[str, Any]:
        cfg.apply_overrides(database.get_all_settings())
        sched_utc: Optional[str] = None
        if req.scheduled_at is not None and req.scheduled_at.strip():
            try:
                sched_utc = _parse_user_datetime(req.scheduled_at, cfg.schedule_timezone)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid scheduled_at: {exc}") from exc

        updated = database.update_post_content(
            post_id=post_id,
            title=req.title,
            content=req.content,
            first_comment=req.first_comment,
            scheduled_at=sched_utc,
            status=req.status,
            attach_mode=req.attach_mode,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Post not found")
        return _serialize_post(updated)

    @api.post("/api/posts/{post_id}/retry")
    def retry_post(post_id: int) -> dict[str, Any]:
        cfg.apply_overrides(database.get_all_settings())
        existing = database.get_post(post_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Post not found")
        allocator = SlotAllocator(
            posting_times=cfg.posting_times,
            timezone_name=cfg.schedule_timezone,
            min_gap_minutes=cfg.min_gap_minutes,
            max_posts_per_day=cfg.max_posts_per_day,
        )
        slots = allocator.allocate_next_slots(1, existing_utc_isos=database.get_scheduled_timestamps())
        updated = database.update_post_content(
            post_id=post_id,
            scheduled_at=slots[0],
            status=PostStatus.SCHEDULED,
            reset_retries=True,
        )
        return _serialize_post(updated)

    @api.delete("/api/posts/{post_id}")
    def delete_post(post_id: int) -> dict[str, int]:
        if not database.delete_post(post_id):
            raise HTTPException(status_code=404, detail="Post not found")
        return {"deleted": post_id}

    @api.post("/api/posts/{post_id}/media")
    async def upload_post_media(
        post_id: int,
        file: UploadFile = File(...),
    ) -> dict[str, Any]:
        post = database.get_post(post_id)
        if not post:
            raise HTTPException(status_code=404, detail="Post not found")
        payload = await file.read()
        if not payload:
            raise HTTPException(status_code=400, detail="Empty file")
        kind = detect_file_kind(file.filename or "upload", payload, file.content_type or "")
        dest_dir = cfg.media_dir / "manual" / f"post_{post_id}"
        dest_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        dest = dest_dir / f"{ts}_{safe_filename(file.filename or 'media')}"
        dest.write_bytes(payload)
        resolved = str(dest.resolve())
        if kind == "pdf":
            updated = database.update_post_media(post_id, document_path=resolved)
        else:
            updated = database.update_post_media(post_id, media_paths=[*post.media_paths, resolved])
        return _serialize_post(updated)

    @api.delete("/api/posts/{post_id}/media")
    def remove_post_media(
        post_id: int,
        index: Optional[int] = Query(None),
        remove_document: bool = Query(False),
    ) -> dict[str, Any]:
        post = database.get_post(post_id)
        if not post:
            raise HTTPException(status_code=404, detail="Post not found")
        if remove_document:
            updated = database.update_post_media(post_id, clear_document=True)
            return _serialize_post(updated)
        if index is not None and 0 <= index < len(post.media_paths):
            new_paths = [p for i, p in enumerate(post.media_paths) if i != index]
            updated = database.update_post_media(post_id, media_paths=new_paths)
            return _serialize_post(updated)
        raise HTTPException(status_code=400, detail="Provide valid media index or remove_document=true")

    @api.post("/api/posts/{post_id}/publish")
    def publish_post(post_id: int, dry_run: bool = Query(False)) -> dict[str, Any]:
        post = database.get_post(post_id)
        if not post:
            raise HTTPException(status_code=404, detail="Post not found")
        runner = SuiteDaemon(settings=cfg, db=database, dry_run=dry_run)
        result = runner.publish_post(post)
        return result.model_dump()

    # ------------------------------------------------------------------
    # Persistent Runtime Configuration
    # ------------------------------------------------------------------
    @api.get("/api/config")
    def get_config() -> dict[str, Any]:
        cfg.apply_overrides(database.get_all_settings())
        return cfg.public_dict()

    @api.patch("/api/config")
    def update_config(payload: dict[str, Any]) -> dict[str, Any]:
        for key, val in payload.items():
            if key not in MUTABLE_SETTING_KEYS:
                continue
            if isinstance(val, list):
                database.set_setting(key, ",".join(str(x) for x in val))
            else:
                database.set_setting(key, str(val))
        cfg.apply_overrides(database.get_all_settings())
        return cfg.public_dict()

    # ------------------------------------------------------------------
    # Background Scheduler Controls
    # ------------------------------------------------------------------
    @api.get("/api/scheduler/status")
    def scheduler_status() -> dict[str, Any]:
        return daemon.status()

    @api.post("/api/scheduler/start")
    def scheduler_start(dry_run: bool = Query(False)) -> dict[str, Any]:
        daemon.dry_run = dry_run
        return daemon.start_background()

    @api.post("/api/scheduler/stop")
    def scheduler_stop() -> dict[str, Any]:
        return daemon.stop_background()

    # ------------------------------------------------------------------
    # LinkedIn Session Controls
    # ------------------------------------------------------------------
    @api.get("/api/linkedin/status")
    def linkedin_status() -> dict[str, Any]:
        return PlaywrightLinkedInPublisher(cfg).session_status()

    @api.post("/api/linkedin/check")
    def linkedin_check() -> dict[str, Any]:
        cfg.apply_overrides(database.get_all_settings())
        pub = create_publisher(cfg, dry_run=False)
        ok, msg = pub.verify_session()
        return {"ok": ok, "backend": pub.name, "message": msg}

    @api.post("/api/linkedin/import-cookie")
    def linkedin_import_cookie(req: CookieImportRequest) -> dict[str, Any]:
        pub = PlaywrightLinkedInPublisher(cfg)
        try:
            path = pub.save_li_at_cookie(req.cookie)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"saved": str(path), "status": pub.session_status()}

    # ------------------------------------------------------------------
    # Downloaded Media File Serving (fast cached thumbnails + full originals)
    # ------------------------------------------------------------------
    thumbs_root = (cfg.data_dir / ".thumbs").resolve()
    thumbs_root.mkdir(parents=True, exist_ok=True)

    @api.api_route("/media/{file_path:path}", methods=["GET", "HEAD"])
    def serve_media(file_path: str):
        candidate = (media_root / file_path).resolve()
        if not str(candidate).startswith(str(media_root)) or not candidate.is_file():
            raise HTTPException(status_code=404, detail="Media file not found")
        return FileResponse(candidate, headers={"Cache-Control": "public, max-age=86400"})

    @api.api_route("/media-thumb/{file_path:path}", methods=["GET", "HEAD"])
    def serve_media_thumb(file_path: str, max_size: int = Query(560, ge=120, le=1200)):
        candidate = (media_root / file_path).resolve()
        if not str(candidate).startswith(str(media_root)) or not candidate.is_file():
            raise HTTPException(status_code=404, detail="Media file not found")
        stat = candidate.stat()
        key = hashlib.sha256(f"{candidate}:{stat.st_mtime_ns}:{max_size}".encode()).hexdigest()[:24]
        thumb_path = thumbs_root / f"{key}.jpg"
        if not thumb_path.exists():
            try:
                with Image.open(candidate) as im:
                    im = im.convert("RGB")
                    im.thumbnail((max_size, max_size))
                    im.save(thumb_path, format="JPEG", quality=82, optimize=True)
            except Exception:
                return FileResponse(candidate, headers={"Cache-Control": "public, max-age=86400"})
        return FileResponse(thumb_path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})

    return api
