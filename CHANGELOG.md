# Changelog — linked-suite

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-12-14

### Added
- **Gmail IMAP Ingestion (`imap-tools`):** Automatic fetching from configurable senders (defaulting to `unionprogrammers3@gmail.com` and `devtlaks@gmail.com`) across INBOX and localized/Arabic Gmail folders.
- **Smart Multi-Format Email Parser (`EmailPostParser`):** Handles `devtlaks` single-post instruction emails, `devtlaks` multi-post RTL HTML card bundles, `unionprogrammers3` `.txt`/`.md` attachments, single & per-post Arabic RTL PDFs, inline multi-post emails, and generic fallback emails.
- **RTL-Aware Arabic PDF Extraction & Mojibake Repair:** Coordinate-based RTL/LTR span reconstruction via PyMuPDF, Arabic Presentation Form normalization, hashtag repair, and automatic multi-pass UTF-8 mojibake repair.
- **Media & Carousel PDF Intelligence:** Magic-byte attachment detection (handling `application/octet-stream` PNGs/PDFs), 1-to-1 post-to-media pairing, and automatic distinction between text-source PDFs and LinkedIn document/carousel PDFs.
- **SQLite Queue & Deduplication:** Persistent storage for monitored senders, processed email UIDs, SHA-256 content-hash deduplication for resent emails, and sync audit history.
- **Collision-Free Auto-Scheduler & Daemon (`APScheduler`):** Timezone-aware slot allocation with daily limits, minimum gap enforcement, and automatic retries.
- **LinkedIn Publishing Backends:** Playwright Chromium automation with persistent cookie sessions, media/document uploads, auto first-comment posting, and safe checkpoint/2FA detection, plus an optional Official LinkedIn REST API backend and safe `dry_run` mode.
- **CLI (`linked-suite`) & RTL FastAPI Web Dashboard:** Full management of senders, sync triggers, queue inspection, media previews, rescheduling, and publishing.
- **Automated Test Suite & Python CI:** 14+ pytest unit/integration tests and GitHub Actions Python test workflow.

## [1.0.0] - 2026-12-02

### Added
- Initial public repository scaffold, bilingual documentation structure, license (MIT), and issue templates.
