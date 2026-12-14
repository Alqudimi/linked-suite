"""Tests for the FastAPI Web Dashboard & REST API endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from linked_suite.config import DEFAULT_SENDERS, Settings
from linked_suite.models import ExtractedPost
from linked_suite.storage.db import Database
from linked_suite.web.app import create_app


def test_web_dashboard_and_api_endpoints(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path,
        database_path=tmp_path / "web.db",
        media_dir=tmp_path / "media",
        linkedin_session_path=tmp_path / "session.json",
        linkedin_backend="dry_run",
    )
    settings.ensure_dirs()
    db = Database(settings.database_path, seed_senders=DEFAULT_SENDERS)

    # Create a real dummy media file and scheduled post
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
    client = TestClient(app)

    # Dashboard HTML
    r = client.get("/")
    assert r.status_code == 200
    assert "linked-suite" in r.text

    # Health & stats
    assert client.get("/api/health").json()["status"] == "ok"
    stats = client.get("/api/stats").json()
    assert stats["enabled_senders"] == 2
    assert stats["scheduled"] == 1

    # Senders CRUD
    r = client.post("/api/senders", json={"email": "new@sender.com", "name": "New"})
    assert r.status_code == 200
    assert len(client.get("/api/senders").json()) == 3
    assert client.delete("/api/senders/new@sender.com").status_code == 200

    # Posts list + media preview serving
    posts = client.get("/api/posts").json()
    assert len(posts) == 1
    assert posts[0]["media_urls"] == ["/media/test_img.png"]
    media_resp = client.get("/media/test_img.png")
    assert media_resp.status_code == 200

    # Dry-run publish endpoint
    pub_resp = client.post(f"/api/posts/{post.id}/publish?dry_run=true").json()
    assert pub_resp["success"] is True
    assert pub_resp["dry_run"] is True
