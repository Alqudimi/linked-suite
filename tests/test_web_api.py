"""Comprehensive tests for the FastAPI Web Dashboard & all REST API endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from linked_suite.config import DEFAULT_SENDERS, Settings
from linked_suite.models import ExtractedPost, PostStatus
from linked_suite.storage.db import Database
from linked_suite.web.app import create_app


def test_web_dashboard_and_full_api_surface(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path,
        database_path=tmp_path / "web.db",
        media_dir=tmp_path / "media",
        linkedin_session_path=tmp_path / "session.json",
        linkedin_backend="dry_run",
    )
    settings.ensure_dirs()
    db = Database(settings.database_path, seed_senders=DEFAULT_SENDERS)

    # Seed one extracted post with real image
    img_path = settings.media_dir / "test_img.png"
    img_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    post = db.add_scheduled_post(
        post=ExtractedPost(
            post_index=1,
            title="Test Post",
            content="Hello LinkedIn from linked-suite! #Python",
            first_comment="https://github.com/Alqudimi/linked-suite",
            hashtags=["#Python"],
            media_paths=[str(img_path.resolve())],
            content_hash="abc123",
            source_pattern="devtlaks_single_text",
        ),
        sender="devtlaks@gmail.com",
        subject="Test Subject",
        scheduled_at="2026-12-20T06:00:00+00:00",
    )

    app = create_app(settings=settings, db=db)
    with TestClient(app) as client:
        # 1. Dashboard HTML
        r = client.get("/")
        assert r.status_code == 200
        assert "linked-suite" in r.text
        assert "editModal" in r.text
        assert "createModal" in r.text

        # 2. Health & stats
        assert client.get("/api/health").json()["status"] == "ok"
        stats = client.get("/api/stats").json()
        assert stats["enabled_senders"] == 2
        assert stats["scheduled"] == 1

        # 3. Senders CRUD
        assert client.post("/api/senders", json={"email": "new@sender.com", "name": "New"}).status_code == 200
        assert len(client.get("/api/senders").json()) == 3
        assert client.patch("/api/senders/new@sender.com?enabled=false").status_code == 200
        assert client.delete("/api/senders/new@sender.com").status_code == 200

        # 4. Posts list + search + media preview + fast thumbnail endpoint
        posts = client.get("/api/posts?search=LinkedIn").json()
        assert len(posts) == 1
        assert posts[0]["media_urls"] == ["/media/test_img.png"]
        assert len(posts[0]["media_items"]) == 1
        assert posts[0]["media_items"][0]["thumb_url"] == "/media-thumb/test_img.png"
        assert client.get("/media/test_img.png").status_code == 200
        assert client.head("/media/test_img.png").status_code == 200
        assert client.get("/media-thumb/test_img.png").status_code == 200

        # 4b. Upload & remove media on existing post
        up_m = client.post(
            f"/api/posts/{post.id}/media",
            files={"file": ("extra.pdf", b"%PDF-1.7\nhello", "application/pdf")},
        )
        assert up_m.status_code == 200
        assert up_m.json()["document_item"]["name"].endswith("extra.pdf")
        del_m = client.delete(f"/api/posts/{post.id}/media?remove_document=true")
        assert del_m.status_code == 200
        assert del_m.json()["document_item"] is None

        # 5. Edit & reschedule post
        upd = client.patch(
            f"/api/posts/{post.id}",
            json={
                "title": "Updated Title",
                "attach_mode": "image",
                "scheduled_at": "2026-12-22T14:00",
            },
        )
        assert upd.status_code == 200
        assert upd.json()["title"] == "Updated Title"
        assert upd.json()["attach_mode"] == "image"

        # 6. Cancel then retry post
        assert client.patch(f"/api/posts/{post.id}", json={"status": PostStatus.CANCELLED.value}).status_code == 200
        retried = client.post(f"/api/posts/{post.id}/retry")
        assert retried.status_code == 200
        assert retried.json()["status"] == "scheduled"

        # 7. Manual post creation with file upload
        manual_resp = client.post(
            "/api/posts",
            data={
                "title": "Manual Launch",
                "content": "Manual post created via Web UI #LinkedSuite",
                "first_comment": "https://github.com/Alqudimi/linked-suite",
            },
            files={"file": ("banner.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, "image/png")},
        )
        assert manual_resp.status_code == 200
        manual_post = manual_resp.json()
        assert manual_post["source_pattern"] == "manual"
        assert len(manual_post["media_urls"]) == 1

        # 8. Dry-run publish endpoint
        pub_resp = client.post(f"/api/posts/{post.id}/publish?dry_run=true").json()
        assert pub_resp["success"] is True
        assert pub_resp["dry_run"] is True

        # 9. Persistent config GET & PATCH
        cfg_resp = client.patch(
            "/api/config",
            json={"posting_times": "10:00,18:00", "max_posts_per_day": 2, "media_preference": "document"},
        )
        assert cfg_resp.status_code == 200
        assert cfg_resp.json()["posting_times"] == ["10:00", "18:00"]
        assert cfg_resp.json()["max_posts_per_day"] == 2
        assert cfg_resp.json()["media_preference"] == "document"

        # 10. LinkedIn session status & cookie import (raw li_at and JSON array)
        st_before = client.get("/api/linkedin/status").json()
        assert st_before["has_li_at"] is False
        imp = client.post("/api/linkedin/import-cookie", json={"cookie": "AQED_TEST_COOKIE_VALUE"})
        assert imp.status_code == 200
        assert imp.json()["status"]["has_li_at"] is True

        # 11. Background scheduler start / status / stop
        assert client.get("/api/scheduler/status").json()["running"] is False
        started = client.post("/api/scheduler/start?dry_run=true").json()
        assert started["running"] is True
        assert started["dry_run"] is True
        stopped = client.post("/api/scheduler/stop").json()
        assert stopped["running"] is False

        # 12. Processed emails & sync runs endpoints
        assert isinstance(client.get("/api/emails").json(), list)
        assert isinstance(client.get("/api/sync-runs").json(), list)

        # 13. Delete manual post
        assert client.delete(f"/api/posts/{manual_post['id']}").status_code == 200
