"""FastAPI Web Dashboard & JSON API for managing senders, Gmail sync, media previews, and scheduled posts."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from linked_suite import __version__
from linked_suite.config import Settings, load_settings
from linked_suite.models import PostStatus
from linked_suite.scheduler.daemon import SuiteDaemon
from linked_suite.scheduler.pipeline import IngestionPipeline
from linked_suite.storage.db import Database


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


class SyncRequest(BaseModel):
    folders: Optional[list[str]] = None
    limit_per_sender: Optional[int] = None
    allow_duplicates: bool = False
    dry_run: bool = False


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>linked-suite — لوحة التحكم والجدولة الذكية</title>
  <style>
    :root { --bg:#0f172a; --card:#1e293b; --muted:#94a3b8; --text:#f8fafc; --accent:#0a66c2; --ok:#22c55e; --warn:#f59e0b; --err:#ef4444; --border:#334155; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:Tahoma,system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); line-height:1.6; }
    header { background:#0b1220; border-bottom:1px solid var(--border); padding:16px 24px; display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; }
    header h1 { margin:0; font-size:1.25rem; }
    header small { color:var(--muted); display:block; font-size:0.82rem; }
    main { max-width:1280px; margin:0 auto; padding:20px; display:grid; gap:20px; }
    .stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; }
    .stat { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px; }
    .stat .num { font-size:1.6rem; font-weight:700; color:#38bdf8; }
    .stat .lbl { color:var(--muted); font-size:0.85rem; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:18px; }
    .card h2 { margin:0 0 12px 0; font-size:1.05rem; }
    .row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
    input, textarea, select { background:#0f172a; color:var(--text); border:1px solid var(--border); border-radius:8px; padding:8px 10px; font-family:inherit; }
    button { background:var(--accent); color:#fff; border:none; border-radius:8px; padding:8px 14px; cursor:pointer; font-weight:600; font-family:inherit; }
    button.secondary { background:#334155; }
    button.danger { background:var(--err); }
    button.ok { background:var(--ok); color:#052e16; }
    button:disabled { opacity:0.5; cursor:not-allowed; }
    .sender-pill { display:inline-flex; align-items:center; gap:8px; background:#0f172a; border:1px solid var(--border); padding:6px 12px; border-radius:999px; font-size:0.9rem; }
    .posts-grid { display:grid; gap:14px; }
    .post { background:#0f172a; border:1px solid var(--border); border-radius:10px; padding:14px; display:grid; gap:10px; }
    .badge { padding:2px 8px; border-radius:999px; font-size:0.78rem; font-weight:700; }
    .badge.scheduled { background:#451a03; color:#fbbf24; }
    .badge.published { background:#052e16; color:#4ade80; }
    .badge.failed { background:#450a0a; color:#f87171; }
    .badge.cancelled, .badge.draft { background:#1e293b; color:#cbd5e1; }
    .post-text { white-space:pre-wrap; background:#111827; padding:12px; border-radius:8px; max-height:240px; overflow:auto; font-size:0.92rem; }
    .thumbs { display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
    .thumbs img { max-height:110px; border-radius:8px; border:1px solid var(--border); }
    .first-comment { background:#172554; border-radius:8px; padding:8px 12px; font-size:0.86rem; color:#bfdbfe; }
    #toast { position:fixed; bottom:20px; left:20px; background:#1e293b; border:1px solid #38bdf8; padding:10px 16px; border-radius:10px; display:none; z-index:999; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>linked-suite — منظومة جلب وجدولة ونشر منشورات لينكدإن من Gmail</h1>
      <small>تطوير: Abdulaziz mohammed Alqudimi (Alqudimi) · v__VERSION__</small>
    </div>
    <div class="row">
      <button id="syncBtn" onclick="runSync(false)">🔄 مزامنة Gmail الآن</button>
      <button class="secondary" onclick="refreshAll()">تحديث</button>
    </div>
  </header>

  <main>
    <section class="stats" id="stats"></section>

    <section class="card">
      <h2>📧 المرسلون المراقبون في Gmail</h2>
      <div class="row" style="margin-bottom:12px;">
        <input id="newSenderEmail" type="email" placeholder="example@gmail.com" style="min-width:260px;" />
        <input id="newSenderName" type="text" placeholder="اسم اختياري" />
        <button onclick="addSender()">+ إضافة مرسل</button>
      </div>
      <div class="row" id="sendersList"></div>
    </section>

    <section class="card">
      <div class="row" style="justify-content:space-between; margin-bottom:12px;">
        <h2 style="margin:0;">🗓️ قائمة المنشورات المجدولة</h2>
        <select id="statusFilter" onchange="loadPosts()">
          <option value="">كل الحالات</option>
          <option value="scheduled">مجدول (scheduled)</option>
          <option value="published">منشور (published)</option>
          <option value="failed">فشل (failed)</option>
          <option value="draft">مسودة (draft)</option>
          <option value="cancelled">ملغي (cancelled)</option>
        </select>
      </div>
      <div class="posts-grid" id="postsList"></div>
    </section>
  </main>

  <div id="toast"></div>

  <script>
    function showToast(msg) {
      const el = document.getElementById('toast');
      el.textContent = msg;
      el.style.display = 'block';
      setTimeout(() => el.style.display = 'none', 4000);
    }

    async function loadStats() {
      const s = await (await fetch('/api/stats')).json();
      const items = [
        ['المرسلون النشطون', s.enabled_senders],
        ['إيميلات معالجة', s.processed_emails],
        ['مجدولة', s.scheduled],
        ['منشورة', s.published],
        ['فاشلة', s.failed],
        ['الإجمالي', s.total_posts],
      ];
      document.getElementById('stats').innerHTML = items.map(([l, n]) =>
        `<div class="stat"><div class="num">${n}</div><div class="lbl">${l}</div></div>`
      ).join('');
    }

    async function loadSenders() {
      const list = await (await fetch('/api/senders')).json();
      document.getElementById('sendersList').innerHTML = list.map(s => `
        <span class="sender-pill">
          <span>${s.enabled ? '🟢' : '⚪'} <b>${s.email}</b></span>
          <button class="secondary" style="padding:3px 8px;font-size:0.78rem;" onclick="toggleSender('${s.email}', ${!s.enabled})">${s.enabled ? 'إيقاف' : 'تفعيل'}</button>
          <button class="danger" style="padding:3px 8px;font-size:0.78rem;" onclick="removeSender('${s.email}')">حذف</button>
        </span>
      `).join('');
    }

    async function addSender() {
      const email = document.getElementById('newSenderEmail').value.trim();
      const name = document.getElementById('newSenderName').value.trim();
      if (!email) return;
      await fetch('/api/senders', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({email, name})
      });
      document.getElementById('newSenderEmail').value = '';
      document.getElementById('newSenderName').value = '';
      showToast('تمت إضافة المرسل: ' + email);
      refreshAll();
    }

    async function toggleSender(email, enabled) {
      await fetch(`/api/senders/${encodeURIComponent(email)}?enabled=${enabled}`, {method:'PATCH'});
      refreshAll();
    }

    async function removeSender(email) {
      await fetch(`/api/senders/${encodeURIComponent(email)}`, {method:'DELETE'});
      showToast('تم حذف المرسل: ' + email);
      refreshAll();
    }

    async function loadPosts() {
      const st = document.getElementById('statusFilter').value;
      const url = '/api/posts' + (st ? `?status=${encodeURIComponent(st)}` : '');
      const posts = await (await fetch(url)).json();
      if (!posts.length) {
        document.getElementById('postsList').innerHTML = '<p style="color:#94a3b8;">لا توجد منشورات بعد — اضغط "مزامنة Gmail الآن" لجلب المنشورات.</p>';
        return;
      }
      document.getElementById('postsList').innerHTML = posts.map(p => {
        const imgs = (p.media_urls || []).map(u => `<a href="${u}" target="_blank"><img src="${u}" alt="media" /></a>`).join('');
        const doc = p.document_url ? `<a href="${p.document_url}" target="_blank" style="color:#38bdf8;">📄 ملف PDF المرفق</a>` : '';
        const fc = p.first_comment ? `<div class="first-comment"><b>أول تعليق تلقائي:</b> ${p.first_comment}</div>` : '';
        return `
          <div class="post">
            <div class="row" style="justify-content:space-between;">
              <div>
                <span class="badge ${p.status}">${p.status}</span>
                <b>#${p.id}</b> — ${p.title || p.subject}
              </div>
              <small style="color:#94a3b8;">${p.sender} · ⏰ ${p.scheduled_at_local} · (${p.source_pattern})</small>
            </div>
            <div class="post-text">${p.content.replace(/</g,'&lt;')}</div>
            ${fc}
            <div class="thumbs">${imgs} ${doc}</div>
            <div class="row">
              <button class="ok" onclick="publishPost(${p.id}, true)">🧪 اختبار نشر (Dry-Run)</button>
              <button onclick="publishPost(${p.id}, false)">🚀 نشر الآن</button>
              <button class="secondary" onclick="cancelPost(${p.id})">إلغاء</button>
            </div>
          </div>
        `;
      }).join('');
    }

    async function runSync(dryRun) {
      const btn = document.getElementById('syncBtn');
      btn.disabled = true;
      btn.textContent = '⏳ جاري المزامنة...';
      try {
        const res = await (await fetch('/api/sync', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({dry_run: dryRun})
        })).json();
        showToast(`تمت المزامنة: ${res.emails_processed} بريد، ${res.posts_scheduled} منشور مجدول، ${res.media_files_saved} وسائط`);
        refreshAll();
      } finally {
        btn.disabled = false;
        btn.textContent = '🔄 مزامنة Gmail الآن';
      }
    }

    async function publishPost(id, dryRun) {
      const res = await (await fetch(`/api/posts/${id}/publish?dry_run=${dryRun}`, {method:'POST'})).json();
      showToast(res.success ? ('✅ ' + (res.message || 'تم النشر')) : ('❌ ' + (res.error || 'فشل النشر')));
      refreshAll();
    }

    async function cancelPost(id) {
      await fetch(`/api/posts/${id}`, {
        method:'PATCH', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({status:'cancelled'})
      });
      refreshAll();
    }

    function refreshAll() { loadStats(); loadSenders(); loadPosts(); }
    refreshAll();
  </script>
</body>
</html>
"""


def create_app(
    settings: Optional[Settings] = None,
    db: Optional[Database] = None,
) -> FastAPI:
    """Create the FastAPI application instance."""
    cfg = settings or load_settings()
    database = db or Database(cfg.database_path, seed_senders=cfg.default_senders)
    media_root = cfg.media_dir.resolve()

    api = FastAPI(
        title="linked-suite API & Dashboard",
        version=__version__,
        description="Smart Gmail-to-LinkedIn content ingestion, media extraction, auto-scheduling & publishing suite.",
    )

    def _to_local_str(iso_utc: str) -> str:
        try:
            dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(ZoneInfo(cfg.schedule_timezone)).strftime("%Y-%m-%d %H:%M %Z")
        except Exception:
            return iso_utc

    def _to_media_url(path_str: Optional[str]) -> Optional[str]:
        if not path_str:
            return None
        try:
            rel = Path(path_str).resolve().relative_to(media_root)
            return f"/media/{rel.as_posix()}"
        except Exception:
            return None

    @api.get("/", response_class=HTMLResponse)
    def dashboard() -> str:
        return DASHBOARD_HTML.replace("__VERSION__", __version__)

    @api.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__}

    @api.get("/api/stats")
    def get_stats() -> dict:
        return database.get_stats()

    @api.get("/api/senders")
    def list_senders() -> list[dict]:
        return [s.model_dump() for s in database.list_senders()]

    @api.post("/api/senders")
    def add_sender(req: SenderCreateRequest) -> dict:
        return database.add_sender(req.email, name=req.name, notes=req.notes).model_dump()

    @api.patch("/api/senders/{email}")
    def toggle_sender(email: str, enabled: bool = Query(...)) -> dict:
        if not database.set_sender_enabled(email, enabled):
            raise HTTPException(status_code=404, detail="Sender not found")
        return {"email": email, "enabled": enabled}

    @api.delete("/api/senders/{email}")
    def delete_sender(email: str) -> dict:
        if not database.remove_sender(email):
            raise HTTPException(status_code=404, detail="Sender not found")
        return {"deleted": email}

    @api.get("/api/posts")
    def list_posts(
        status: Optional[str] = None,
        sender: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict]:
        posts = database.list_posts(status=status, sender=sender, limit=limit)
        out = []
        for p in posts:
            d = p.model_dump()
            d["scheduled_at_local"] = _to_local_str(p.scheduled_at)
            d["media_urls"] = [u for u in (_to_media_url(m) for m in p.media_paths) if u]
            d["document_url"] = _to_media_url(p.document_path)
            out.append(d)
        return out

    @api.get("/api/posts/{post_id}")
    def get_post(post_id: int) -> dict:
        p = database.get_post(post_id)
        if not p:
            raise HTTPException(status_code=404, detail="Post not found")
        d = p.model_dump()
        d["scheduled_at_local"] = _to_local_str(p.scheduled_at)
        d["media_urls"] = [u for u in (_to_media_url(m) for m in p.media_paths) if u]
        d["document_url"] = _to_media_url(p.document_path)
        return d

    @api.patch("/api/posts/{post_id}")
    def update_post(post_id: int, req: PostUpdateRequest) -> dict:
        updated = database.update_post_content(
            post_id=post_id,
            title=req.title,
            content=req.content,
            first_comment=req.first_comment,
            scheduled_at=req.scheduled_at,
            status=req.status,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Post not found")
        return updated.model_dump()

    @api.delete("/api/posts/{post_id}")
    def delete_post(post_id: int) -> dict:
        if not database.delete_post(post_id):
            raise HTTPException(status_code=404, detail="Post not found")
        return {"deleted": post_id}

    @api.post("/api/sync")
    def trigger_sync(req: SyncRequest) -> dict:
        pipeline = IngestionPipeline(settings=cfg, db=database)
        summary = pipeline.sync(
            folders=req.folders,
            limit_per_sender=req.limit_per_sender,
            allow_duplicates=req.allow_duplicates,
            dry_run=req.dry_run,
        )
        return summary.model_dump()

    @api.post("/api/posts/{post_id}/publish")
    def publish_post(post_id: int, dry_run: bool = Query(False)) -> dict:
        post = database.get_post(post_id)
        if not post:
            raise HTTPException(status_code=404, detail="Post not found")
        daemon = SuiteDaemon(settings=cfg, db=database, dry_run=dry_run)
        result = daemon.publish_post(post)
        return result.model_dump()

    @api.get("/media/{file_path:path}")
    def serve_media(file_path: str):
        candidate = (media_root / file_path).resolve()
        if not str(candidate).startswith(str(media_root)) or not candidate.is_file():
            raise HTTPException(status_code=404, detail="Media file not found")
        return FileResponse(candidate)

    return api
