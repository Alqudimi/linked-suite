"""Rich command-line interface for linked-suite."""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from linked_suite import __version__
from linked_suite.config import MUTABLE_SETTING_KEYS, Settings, load_settings
from linked_suite.gmail.fetcher import GmailFetcher
from linked_suite.gmail.text_utils import compute_content_hash, extract_hashtags, safe_filename
from linked_suite.linkedin.factory import create_publisher
from linked_suite.linkedin.playwright_publisher import PlaywrightLinkedInPublisher
from linked_suite.models import AttachMode, ExtractedPost, PostStatus
from linked_suite.scheduler.daemon import SuiteDaemon
from linked_suite.scheduler.pipeline import IngestionPipeline
from linked_suite.scheduler.slot_allocator import SlotAllocator
from linked_suite.storage.db import Database

app = typer.Typer(
    name="linked-suite",
    help="Smart Gmail-to-LinkedIn content ingestion, media extraction, auto-scheduling & publishing suite.",
    no_args_is_help=True,
)
senders_app = typer.Typer(help="Manage monitored Gmail sender addresses.")
queue_app = typer.Typer(help="Inspect, create, edit, and manage scheduled LinkedIn posts.")
linkedin_app = typer.Typer(help="Manage and verify LinkedIn authentication sessions.")
config_app = typer.Typer(help="View and update persistent runtime schedule & system settings.")

app.add_typer(senders_app, name="senders")
app.add_typer(queue_app, name="queue")
app.add_typer(linkedin_app, name="linkedin")
app.add_typer(config_app, name="config")

console = Console()


def _bootstrap(env_file: Optional[Path] = None, verbose: bool = False) -> tuple[Settings, Database]:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    settings = load_settings(env_file=env_file)
    db = Database(settings.database_path, seed_senders=settings.default_senders)
    settings.apply_overrides(db.get_all_settings())
    return settings, db


def _format_local_time(iso_utc: str, tz_name: str) -> str:
    if not iso_utc:
        return "-"
    try:
        dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        local_dt = dt.astimezone(ZoneInfo(tz_name))
        return local_dt.strftime("%Y-%m-%d %H:%M %Z")
    except Exception:
        return iso_utc


def _parse_local_datetime(when: str, tz_name: str) -> str:
    dt = datetime.fromisoformat(when.strip().replace(" ", "T").replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(tz_name))
    return dt.astimezone(timezone.utc).isoformat()


@app.command()
def version() -> None:
    """Show linked-suite version and author info."""
    console.print(
        f"[bold cyan]linked-suite[/bold cyan] v{__version__} — "
        "by Abdulaziz mohammed Alqudimi (https://github.com/Alqudimi/linked-suite)"
    )


@app.command()
def folders(
    env_file: Optional[Path] = typer.Option(None, "--env", help="Path to .env file"),
) -> None:
    """List available Gmail IMAP folders/labels."""
    settings, _ = _bootstrap(env_file)
    fetcher = GmailFetcher(settings)
    folder_list = fetcher.list_folders()
    table = Table(title=f"Gmail IMAP Folders ({settings.gmail_email})")
    table.add_column("#", justify="right")
    table.add_column("Folder Name", style="cyan")
    for idx, name in enumerate(folder_list, start=1):
        table.add_row(str(idx), name)
    console.print(table)


@app.command()
def sync(
    folder: Optional[list[str]] = typer.Option(None, "--folder", "-f", help="IMAP folder(s) to scan"),
    sender: Optional[list[str]] = typer.Option(None, "--sender", "-s", help="Override sender email(s)"),
    limit: Optional[int] = typer.Option(None, "--limit", "-n", help="Max new emails per sender"),
    allow_duplicates: bool = typer.Option(False, "--allow-duplicates", help="Allow scheduling duplicate post content"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Parse without writing to DB or saving media"),
    draft: bool = typer.Option(False, "--draft", help="Save extracted posts as drafts instead of scheduled"),
    env_file: Optional[Path] = typer.Option(None, "--env", help="Path to .env file"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Fetch new emails from monitored Gmail senders, download media, and auto-schedule posts."""
    settings, db = _bootstrap(env_file, verbose=verbose)
    pipeline = IngestionPipeline(settings=settings, db=db)

    summary = pipeline.sync(
        folders=folder or None,
        senders_override=sender or None,
        limit_per_sender=limit,
        allow_duplicates=allow_duplicates,
        dry_run=dry_run,
        initial_status=PostStatus.DRAFT if draft else PostStatus.SCHEDULED,
    )

    panel_body = (
        f"[bold]Folders scanned:[/bold] {', '.join(summary.folders_scanned)}\n"
        f"[bold]Senders queried:[/bold] {', '.join(summary.senders_queried)}\n"
        f"[bold]New emails fetched:[/bold] {summary.emails_fetched}\n"
        f"[bold]Emails processed:[/bold] {summary.emails_processed}\n"
        f"[bold]Posts extracted:[/bold] {summary.posts_extracted}\n"
        f"[bold]Posts scheduled:[/bold] [green]{summary.posts_scheduled}[/green]\n"
        f"[bold]Duplicates skipped:[/bold] [yellow]{summary.posts_skipped_duplicate}[/yellow]\n"
        f"[bold]Media files saved:[/bold] {summary.media_files_saved}"
    )
    if summary.errors:
        panel_body += "\n[bold red]Errors:[/bold red]\n" + "\n".join(f"• {e}" for e in summary.errors)

    console.print(Panel(panel_body, title="Gmail Sync Summary" + (" [DRY-RUN]" if dry_run else ""), border_style="cyan"))


@app.command()
def stats(
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Show current linked-suite queue and ingestion statistics."""
    _, db = _bootstrap(env_file)
    st = db.get_stats()
    table = Table(title="linked-suite Statistics")
    table.add_column("Metric", style="bold")
    table.add_column("Count", justify="right", style="cyan")
    for k, v in st.items():
        table.add_row(k, str(v))
    console.print(table)


# ------------------------------------------------------------------
# Persistent Config subcommands
# ------------------------------------------------------------------
@config_app.command("show")
def config_show(env_file: Optional[Path] = typer.Option(None, "--env")) -> None:
    """Display active non-secret runtime settings."""
    settings, _ = _bootstrap(env_file)
    table = Table(title="Active linked-suite Configuration")
    table.add_column("Key", style="cyan")
    table.add_column("Value")
    for k, v in settings.public_dict().items():
        table.add_row(k, str(v))
    console.print(table)


@config_app.command("set")
def config_set(
    key: str = typer.Argument(..., help=f"One of: {', '.join(MUTABLE_SETTING_KEYS)}"),
    value: str = typer.Argument(..., help="New setting value"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Persist a runtime configuration override into SQLite."""
    if key not in MUTABLE_SETTING_KEYS:
        console.print(f"[red]Unknown or immutable key {key!r}.[/red] Allowed: {', '.join(MUTABLE_SETTING_KEYS)}")
        raise typer.Exit(1)
    _, db = _bootstrap(env_file)
    db.set_setting(key, value)
    console.print(f"[green]Updated setting:[/green] {key} = {value}")


@config_app.command("reset")
def config_reset(
    key: str = typer.Argument(..., help="Setting key to reset to .env/default"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Remove a SQLite override so a setting reverts to .env / default."""
    _, db = _bootstrap(env_file)
    if db.delete_setting(key):
        console.print(f"[yellow]Reset setting:[/yellow] {key}")
    else:
        console.print(f"[dim]No custom override found for {key}.[/dim]")


# ------------------------------------------------------------------
# Senders subcommands
# ------------------------------------------------------------------
@senders_app.command("list")
def senders_list(env_file: Optional[Path] = typer.Option(None, "--env")) -> None:
    """List all configured Gmail senders."""
    _, db = _bootstrap(env_file)
    rows = db.list_senders()
    table = Table(title="Monitored Gmail Senders")
    table.add_column("Email", style="cyan")
    table.add_column("Name")
    table.add_column("Enabled")
    table.add_column("Notes")
    for s in rows:
        table.add_row(s.email, s.name or "-", "[green]Yes[/green]" if s.enabled else "[red]No[/red]", s.notes or "-")
    console.print(table)


@senders_app.command("add")
def senders_add(
    email: str = typer.Argument(..., help="Sender email address to monitor"),
    name: str = typer.Option("", "--name", "-n", help="Friendly label for sender"),
    notes: str = typer.Option("", "--notes", help="Optional notes"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Add a new monitored Gmail sender."""
    _, db = _bootstrap(env_file)
    rec = db.add_sender(email=email, name=name, notes=notes, enabled=True)
    console.print(f"[green]Added/updated monitored sender:[/green] {rec.email}")


@senders_app.command("remove")
def senders_remove(
    email: str = typer.Argument(..., help="Sender email address to remove"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Remove a sender from the monitored list."""
    _, db = _bootstrap(env_file)
    if db.remove_sender(email):
        console.print(f"[yellow]Removed sender:[/yellow] {email}")
    else:
        console.print(f"[red]Sender not found:[/red] {email}")


@senders_app.command("enable")
def senders_enable(email: str, env_file: Optional[Path] = typer.Option(None, "--env")) -> None:
    """Enable a monitored sender."""
    _, db = _bootstrap(env_file)
    if db.set_sender_enabled(email, True):
        console.print(f"[green]Enabled sender:[/green] {email}")
    else:
        console.print(f"[red]Sender not found:[/red] {email}")


@senders_app.command("disable")
def senders_disable(email: str, env_file: Optional[Path] = typer.Option(None, "--env")) -> None:
    """Disable a monitored sender without deleting it."""
    _, db = _bootstrap(env_file)
    if db.set_sender_enabled(email, False):
        console.print(f"[yellow]Disabled sender:[/yellow] {email}")
    else:
        console.print(f"[red]Sender not found:[/red] {email}")


# ------------------------------------------------------------------
# Queue subcommands
# ------------------------------------------------------------------
@queue_app.command("list")
def queue_list(
    status: Optional[str] = typer.Option(None, "--status", help="Filter by status (scheduled|published|failed|draft|cancelled)"),
    sender: Optional[str] = typer.Option(None, "--sender", help="Filter by sender email"),
    search: Optional[str] = typer.Option(None, "--search", "-q", help="Search text in title/content"),
    limit: int = typer.Option(30, "--limit", "-n"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """List scheduled/processed posts in the queue."""
    settings, db = _bootstrap(env_file)
    posts = db.list_posts(status=status, sender=sender, search=search, limit=limit)
    table = Table(title=f"LinkedIn Publishing Queue ({len(posts)} shown)")
    table.add_column("ID", justify="right", style="bold")
    table.add_column("Status")
    table.add_column("Scheduled At")
    table.add_column("Sender", style="cyan")
    table.add_column("Pattern")
    table.add_column("Media/Doc")
    table.add_column("Title / Preview")
    for p in posts:
        color = {
            PostStatus.SCHEDULED: "yellow",
            PostStatus.PUBLISHED: "green",
            PostStatus.FAILED: "red",
            PostStatus.DRAFT: "blue",
            PostStatus.CANCELLED: "dim",
            PostStatus.PUBLISHING: "magenta",
        }.get(p.status, "white")
        media_desc = f"{len(p.media_paths)} img" + (" + PDF" if p.document_path else "")
        preview = (p.title or p.content.splitlines()[0])[:48]
        table.add_row(
            str(p.id),
            f"[{color}]{p.status.value}[/{color}]",
            _format_local_time(p.scheduled_at, settings.schedule_timezone),
            p.sender,
            p.source_pattern,
            media_desc,
            preview,
        )
    console.print(table)


@queue_app.command("show")
def queue_show(
    post_id: int = typer.Argument(..., help="Post ID"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Show full details, media paths, attach mode, and first comment of a scheduled post."""
    settings, db = _bootstrap(env_file)
    post = db.get_post(post_id)
    if not post:
        console.print(f"[red]Post #{post_id} not found.[/red]")
        raise typer.Exit(1)

    meta = (
        f"[bold]ID:[/bold] {post.id} | [bold]Status:[/bold] {post.status.value} | "
        f"[bold]Mode:[/bold] {post.attach_mode.value} | [bold]Pattern:[/bold] {post.source_pattern}\n"
        f"[bold]Sender:[/bold] {post.sender}\n"
        f"[bold]Subject:[/bold] {post.subject}\n"
        f"[bold]Scheduled At:[/bold] {_format_local_time(post.scheduled_at, settings.schedule_timezone)}\n"
        f"[bold]Media:[/bold] {', '.join(post.media_paths) or 'None'}\n"
        f"[bold]Document PDF:[/bold] {post.document_path or 'None'}\n"
        f"[bold]First Comment:[/bold] {post.first_comment or 'None'}\n"
        f"[bold]Hashtags:[/bold] {' '.join(post.hashtags) or 'None'}"
    )
    if post.last_error:
        meta += f"\n[bold red]Last Error:[/bold red] {post.last_error}"
    console.print(Panel(meta, title=f"Post #{post.id}: {post.title}", border_style="cyan"))
    console.print(Panel(post.content, title="Post Content", border_style="green"))


@queue_app.command("create")
def queue_create(
    content: str = typer.Option(..., "--content", "-c", help="Post text content"),
    title: str = typer.Option("", "--title", "-t", help="Optional post title"),
    first_comment: str = typer.Option("", "--first-comment", help="Optional automatic first comment"),
    media: Optional[Path] = typer.Option(None, "--media", "-m", help="Optional image/video file to attach"),
    document: Optional[Path] = typer.Option(None, "--document", "-d", help="Optional PDF document to attach"),
    when: Optional[str] = typer.Option(None, "--when", help="Optional schedule time (YYYY-MM-DD HH:MM)"),
    attach_mode: AttachMode = typer.Option(AttachMode.AUTO, "--attach-mode"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Manually create and schedule a LinkedIn post."""
    settings, db = _bootstrap(env_file)
    manual_dir = settings.media_dir / "manual"
    manual_dir.mkdir(parents=True, exist_ok=True)

    media_paths: list[str] = []
    if media:
        if not media.is_file():
            console.print(f"[red]Media file not found:[/red] {media}")
            raise typer.Exit(1)
        dest = manual_dir / f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{safe_filename(media.name)}"
        shutil.copy2(media, dest)
        media_paths.append(str(dest.resolve()))

    doc_path: Optional[str] = None
    if document:
        if not document.is_file():
            console.print(f"[red]Document file not found:[/red] {document}")
            raise typer.Exit(1)
        dest = manual_dir / f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{safe_filename(document.name)}"
        shutil.copy2(document, dest)
        doc_path = str(dest.resolve())

    if when:
        slot_iso = _parse_local_datetime(when, settings.schedule_timezone)
    else:
        allocator = SlotAllocator(
            posting_times=settings.posting_times,
            timezone_name=settings.schedule_timezone,
            min_gap_minutes=settings.min_gap_minutes,
            max_posts_per_day=settings.max_posts_per_day,
        )
        slot_iso = allocator.allocate_next_slots(1, existing_utc_isos=db.get_scheduled_timestamps())[0]

    saved = db.add_scheduled_post(
        post=ExtractedPost(
            post_index=1,
            title=title or content.splitlines()[0][:60],
            content=content.strip(),
            first_comment=first_comment.strip(),
            hashtags=extract_hashtags(content),
            media_paths=media_paths,
            document_path=doc_path,
            attach_mode=attach_mode,
            content_hash=compute_content_hash(content),
            source_pattern="manual",
        ),
        sender="manual@local",
        subject=title or "Manual Post",
        scheduled_at=slot_iso,
    )
    console.print(
        f"[green]Created post #{saved.id}[/green] scheduled for {_format_local_time(saved.scheduled_at, settings.schedule_timezone)}"
    )


@queue_app.command("edit")
def queue_edit(
    post_id: int,
    title: Optional[str] = typer.Option(None, "--title"),
    content: Optional[str] = typer.Option(None, "--content"),
    first_comment: Optional[str] = typer.Option(None, "--first-comment"),
    attach_mode: Optional[AttachMode] = typer.Option(None, "--attach-mode"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Edit title, body, first comment, or attach mode of a queued post."""
    _, db = _bootstrap(env_file)
    updated = db.update_post_content(
        post_id=post_id,
        title=title,
        content=content,
        first_comment=first_comment,
        attach_mode=attach_mode,
    )
    if not updated:
        console.print(f"[red]Post #{post_id} not found.[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Updated post #{post_id}.[/green]")


@queue_app.command("reschedule")
def queue_reschedule(
    post_id: int,
    when: str = typer.Argument(..., help="New schedule time (YYYY-MM-DD HH:MM in configured timezone, or ISO-8601)"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Reschedule a post to a specific date and time."""
    settings, db = _bootstrap(env_file)
    try:
        utc_iso = _parse_local_datetime(when, settings.schedule_timezone)
    except Exception as exc:
        console.print(f"[red]Invalid datetime {when!r}: {exc}[/red]")
        raise typer.Exit(1)

    updated = db.update_post_content(post_id, scheduled_at=utc_iso, status=PostStatus.SCHEDULED)
    if not updated:
        console.print(f"[red]Post #{post_id} not found.[/red]")
        raise typer.Exit(1)
    console.print(
        f"[green]Rescheduled post #{post_id}[/green] to {_format_local_time(utc_iso, settings.schedule_timezone)}"
    )


@queue_app.command("retry")
def queue_retry(post_id: int, env_file: Optional[Path] = typer.Option(None, "--env")) -> None:
    """Reset retry count and re-schedule a failed or cancelled post into the next free slot."""
    settings, db = _bootstrap(env_file)
    if not db.get_post(post_id):
        console.print(f"[red]Post #{post_id} not found.[/red]")
        raise typer.Exit(1)
    allocator = SlotAllocator(
        posting_times=settings.posting_times,
        timezone_name=settings.schedule_timezone,
        min_gap_minutes=settings.min_gap_minutes,
        max_posts_per_day=settings.max_posts_per_day,
    )
    slot_iso = allocator.allocate_next_slots(1, existing_utc_isos=db.get_scheduled_timestamps())[0]
    db.update_post_content(post_id, scheduled_at=slot_iso, status=PostStatus.SCHEDULED, reset_retries=True)
    console.print(
        f"[green]Re-queued post #{post_id}[/green] for {_format_local_time(slot_iso, settings.schedule_timezone)}"
    )


@queue_app.command("cancel")
def queue_cancel(post_id: int, env_file: Optional[Path] = typer.Option(None, "--env")) -> None:
    """Cancel a scheduled post."""
    _, db = _bootstrap(env_file)
    updated = db.update_post_content(post_id, status=PostStatus.CANCELLED)
    if not updated:
        console.print(f"[red]Post #{post_id} not found.[/red]")
        raise typer.Exit(1)
    console.print(f"[yellow]Cancelled post #{post_id}.[/yellow]")


@queue_app.command("delete")
def queue_delete(post_id: int, env_file: Optional[Path] = typer.Option(None, "--env")) -> None:
    """Delete a post from the queue database."""
    _, db = _bootstrap(env_file)
    if db.delete_post(post_id):
        console.print(f"[yellow]Deleted post #{post_id}.[/yellow]")
    else:
        console.print(f"[red]Post #{post_id} not found.[/red]")


# ------------------------------------------------------------------
# Publishing & Daemon commands
# ------------------------------------------------------------------
@app.command()
def publish(
    post_id: int = typer.Argument(..., help="Post ID to publish now"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Validate without posting to LinkedIn"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Immediately publish a single post by ID."""
    settings, db = _bootstrap(env_file)
    post = db.get_post(post_id)
    if not post:
        console.print(f"[red]Post #{post_id} not found.[/red]")
        raise typer.Exit(1)
    daemon = SuiteDaemon(settings=settings, db=db, dry_run=dry_run)
    result = daemon.publish_post(post)
    if result.success:
        console.print(f"[green]SUCCESS[/green] ({result.backend}): {result.message} {result.post_url or ''}")
    else:
        console.print(f"[red]FAILED[/red] ({result.backend}): {result.error}")
        raise typer.Exit(1)


@app.command("publish-due")
def publish_due(
    dry_run: bool = typer.Option(False, "--dry-run", help="Validate due posts without publishing"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Publish all currently due scheduled posts."""
    settings, db = _bootstrap(env_file)
    daemon = SuiteDaemon(settings=settings, db=db, dry_run=dry_run)
    outcomes = daemon.publish_due_posts()
    if not outcomes:
        console.print("[dim]No posts are currently due.[/dim]")
        return
    for pid, res in outcomes:
        status_txt = "[green]OK[/green]" if res.success else f"[red]FAIL[/red]: {res.error}"
        console.print(f"Post #{pid}: {status_txt} {res.message}")


@app.command()
def run(
    poll_minutes: Optional[int] = typer.Option(None, "--poll-minutes", help="Minutes between Gmail sync runs"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Run daemon in safe dry-run mode"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Start the continuous automated Gmail-to-LinkedIn scheduler daemon."""
    settings, db = _bootstrap(env_file, verbose=verbose)
    daemon = SuiteDaemon(settings=settings, db=db, dry_run=dry_run)
    daemon.run_forever(poll_minutes=poll_minutes)


# ------------------------------------------------------------------
# LinkedIn session commands
# ------------------------------------------------------------------
@linkedin_app.command("status")
def linkedin_status(env_file: Optional[Path] = typer.Option(None, "--env")) -> None:
    """Show local LinkedIn session file and credential readiness without launching a browser."""
    settings, _ = _bootstrap(env_file)
    info = PlaywrightLinkedInPublisher(settings).session_status()
    table = Table(title="LinkedIn Session Status")
    table.add_column("Field", style="cyan")
    table.add_column("Value")
    for k, v in info.items():
        table.add_row(k, str(v))
    console.print(table)


@linkedin_app.command("check")
def linkedin_check(
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Verify LinkedIn authentication / session without publishing anything."""
    settings, _ = _bootstrap(env_file)
    pub = create_publisher(settings, dry_run=False)
    ok, msg = pub.verify_session()
    if ok:
        console.print(f"[green]LinkedIn Ready ({pub.name}):[/green] {msg}")
    else:
        console.print(f"[yellow]LinkedIn Check ({pub.name}):[/yellow] {msg}")
        raise typer.Exit(1)


@linkedin_app.command("login")
def linkedin_login(
    headed: bool = typer.Option(True, "--headed/--headless", help="Open visible browser for 2FA/verification"),
    wait_seconds: int = typer.Option(180, "--wait-seconds", help="Seconds to wait for interactive verification"),
    prompt_code: bool = typer.Option(True, "--prompt-code/--no-prompt-code", help="Prompt in terminal for 6-digit email verification code if requested"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Log in to LinkedIn and persist browser session cookies to data/linkedin_session.json."""
    settings, _ = _bootstrap(env_file)
    pub = PlaywrightLinkedInPublisher(settings, headless=not headed)
    code_provider = (
        (lambda: typer.prompt("Enter the 6-digit LinkedIn verification code sent to your email"))
        if prompt_code
        else None
    )
    ok, msg = pub.verify_session(
        interactive_wait_seconds=wait_seconds if headed else 0,
        verification_code_provider=code_provider,
    )
    if ok:
        console.print(f"[green]{msg}[/green]")
    else:
        console.print(f"[red]{msg}[/red]")
        raise typer.Exit(1)


@linkedin_app.command("import-cookie")
def linkedin_import_cookie(
    li_at: str = typer.Argument(..., help="Your LinkedIn `li_at` session cookie value or JSON cookie array"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Save a LinkedIn `li_at` browser cookie into data/linkedin_session.json for headless publishing."""
    settings, _ = _bootstrap(env_file)
    pub = PlaywrightLinkedInPublisher(settings)
    path = pub.save_li_at_cookie(li_at)
    console.print(f"[green]Saved LinkedIn session cookie to:[/green] {path}")


# ------------------------------------------------------------------
# Web Dashboard command
# ------------------------------------------------------------------
@app.command()
def web(
    host: Optional[str] = typer.Option(None, "--host"),
    port: Optional[int] = typer.Option(None, "--port"),
    with_scheduler: bool = typer.Option(False, "--with-scheduler/--no-scheduler", help="Auto-start background Gmail sync & LinkedIn scheduler inside the web server"),
    dry_run: bool = typer.Option(False, "--dry-run", help="If --with-scheduler is set, run scheduler in dry-run mode"),
    env_file: Optional[Path] = typer.Option(None, "--env"),
) -> None:
    """Start the Arabic/English RTL Web Dashboard & REST API (FastAPI + Uvicorn)."""
    import uvicorn

    from linked_suite.web.app import create_app

    settings, db = _bootstrap(env_file)
    fastapi_app = create_app(
        settings=settings,
        db=db,
        start_scheduler=with_scheduler,
        scheduler_dry_run=dry_run,
    )
    uvicorn.run(
        fastapi_app,
        host=host or settings.web_host,
        port=port or settings.web_port,
    )


if __name__ == "__main__":
    app()
