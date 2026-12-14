"""End-to-end CLI interface tests using Typer's CliRunner."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from linked_suite.cli import app

runner = CliRunner()


def test_cli_senders_config_queue_and_linkedin_commands(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "cli.db"))
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("LINKEDIN_SESSION_PATH", str(tmp_path / "session.json"))

    # version
    res = runner.invoke(app, ["version"])
    assert res.exit_code == 0
    assert "linked-suite" in res.stdout

    # default senders
    res = runner.invoke(app, ["senders", "list"])
    assert res.exit_code == 0
    assert "unionprogrammers3@gmail.com" in res.stdout
    assert "devtlaks@gmail.com" in res.stdout

    # add/disable/enable/remove sender
    assert runner.invoke(app, ["senders", "add", "team@example.com", "--name", "Team"]).exit_code == 0
    assert runner.invoke(app, ["senders", "disable", "team@example.com"]).exit_code == 0
    assert runner.invoke(app, ["senders", "enable", "team@example.com"]).exit_code == 0
    assert runner.invoke(app, ["senders", "remove", "team@example.com"]).exit_code == 0

    # persistent config set/show/reset
    assert runner.invoke(app, ["config", "set", "max_posts_per_day", "4"]).exit_code == 0
    res = runner.invoke(app, ["config", "show"])
    assert res.exit_code == 0
    assert "4" in res.stdout
    assert runner.invoke(app, ["config", "reset", "max_posts_per_day"]).exit_code == 0

    # manual queue create / show / edit / reschedule / cancel / retry / publish dry-run / delete
    img = tmp_path / "sample.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    res = runner.invoke(
        app,
        [
            "queue",
            "create",
            "--title",
            "CLI Post",
            "--content",
            "Testing CLI manual post creation #Python",
            "--first-comment",
            "https://github.com/Alqudimi/linked-suite",
            "--media",
            str(img),
        ],
    )
    assert res.exit_code == 0
    assert "Created post #1" in res.stdout

    assert runner.invoke(app, ["queue", "show", "1"]).exit_code == 0
    assert runner.invoke(app, ["queue", "edit", "1", "--title", "CLI Post v2", "--attach-mode", "image"]).exit_code == 0
    assert runner.invoke(app, ["queue", "reschedule", "1", "2026-12-25 14:00"]).exit_code == 0
    assert runner.invoke(app, ["queue", "cancel", "1"]).exit_code == 0
    assert runner.invoke(app, ["queue", "retry", "1"]).exit_code == 0
    assert runner.invoke(app, ["publish", "1", "--dry-run"]).exit_code == 0
    assert runner.invoke(app, ["stats"]).exit_code == 0

    # linkedin cookie import & offline status
    assert runner.invoke(app, ["linkedin", "import-cookie", "AQED_CLI_TEST"]).exit_code == 0
    res = runner.invoke(app, ["linkedin", "status"])
    assert res.exit_code == 0
    assert "True" in res.stdout

    assert runner.invoke(app, ["queue", "delete", "1"]).exit_code == 0
