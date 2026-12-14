# Architecture — linked-suite

## Design Summary

`linked-suite` is a modular Python package (`src/linked_suite/`) engineered to ingest LinkedIn content emails from Gmail over IMAP (`imap-tools`), extract post text, media, document PDFs, and first comments across heterogeneous sender formats, deduplicate and auto-schedule posts into SQLite, and publish them automatically to LinkedIn.

## System Data Flow

```text
Gmail IMAP (imap.gmail.com:993)
  │  Monitored Senders (default: unionprogrammers3@gmail.com, devtlaks@gmail.com)
  ▼
GmailFetcher (imap-tools)
  │  Fetches unprocessed UIDs, detects file kinds via magic bytes,
  │  saves media/attachments into data/media/<sender>/<uid>/
  ▼
EmailPostParser (Multi-Strategy Engine)
  │  1. devtlaks_single_text       (instruction header + first comment + image + carousel PDF)
  │  2. devtlaks_html_cards        (RTL HTML cards + per-post banners/PDFs/first comments)
  │  3. attached_text_or_markdown  (all_posts.txt / linkedin_posts*.md + Markdown cleaner)
  │  4. attached_per_post_pdfs     (linkedin_post_1..3.pdf via RTL PyMuPDF span ordering)
  │  5. attached_bundle_pdf        (linkedin_posts*.pdf via RTL PyMuPDF + multi-post splitter)
  │  6. inline_multi_post          (Arabic/English inline 3-post emails + mojibake repair)
  │  7. generic_single_post        (future-proof fallback for any custom sender)
  ▼
IngestionPipeline + SlotAllocator
  │  SHA-256 content deduplication + collision-free timezone-aware slot allocation
  ▼
SQLite Storage (data/linked_suite.db)
  │  Tables: senders, processed_emails, scheduled_posts, sync_runs
  ▼
SuiteDaemon (APScheduler) ──► LinkedIn Publishers (Playwright / REST API / DryRun)
  │
  └──► CLI (Typer + Rich) & RTL Web Dashboard (FastAPI)
```

## Module Responsibilities

| Module | Responsibility |
|---|---|
| `linked_suite.config` | Loads `.env` & env vars (`EMAIL_APP`, `EMAIL_APP_PASSWORD`, `LINKEDIN_EMAIL`, `LINKEDIN_PASSWORD`, etc.) |
| `linked_suite.gmail.text_utils` | Mojibake repair, magic-byte file detection, RTL Arabic PDF span reconstruction, Markdown cleanup |
| `linked_suite.gmail.parser` | 6-pattern + generic email parser & 1-to-1 post-to-media/PDF pairing |
| `linked_suite.gmail.fetcher` | `imap-tools` IMAP SSL client & attachment downloader |
| `linked_suite.storage.db` | SQLite WAL persistence for senders, processed UIDs, scheduled posts, and sync logs |
| `linked_suite.scheduler.slot_allocator` | Collision-free publishing time-slot allocator respecting timezone, daily caps & min gaps |
| `linked_suite.scheduler.pipeline` | End-to-end sync -> parse -> deduplicate -> schedule orchestrator |
| `linked_suite.scheduler.daemon` | APScheduler background daemon polling Gmail & publishing due posts with retry backoff |
| `linked_suite.linkedin.*` | Playwright Chromium publisher (persistent session + auto first-comment), Official REST API publisher, DryRun |
| `linked_suite.cli` | Rich CLI entry point (`linked-suite`) |
| `linked_suite.web.app` | FastAPI JSON API & RTL Arabic/English Web Dashboard |

---

Maintained by [Abdulaziz mohammed Alqudimi](https://github.com/Alqudimi) (`Alqudimi`) · abodx1234freey@gmail.com
