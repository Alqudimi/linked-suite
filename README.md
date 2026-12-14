# linked-suite

[![CI](https://github.com/Alqudimi/linked-suite/actions/workflows/ci.yml/badge.svg)](https://github.com/Alqudimi/linked-suite/actions/workflows/ci.yml)
[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Alqudimi/linked-suite/blob/main/notebooks/linked_suite_colab.ipynb)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/Alqudimi/linked-suite/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![GitHub stars](https://img.shields.io/github/stars/Alqudimi/linked-suite?style=social)](https://github.com/Alqudimi/linked-suite/stargazers)

**Smart Gmail-to-LinkedIn Content Ingestion, Media Extraction, Auto-Scheduling & Publishing Suite**

منظومة ذكية متكاملة لجلب محتوى منشورات لينكدإن ووسائطها من بريد Gmail عبر `imap-tools`، تحليلها واستخراج نصوصها ومرفقاتها بذكاء، وجدولتها ونشرها تلقائياً على LinkedIn.

> Developed and maintained by **[Abdulaziz mohammed Alqudimi](https://github.com/Alqudimi)** (`Alqudimi`) · abodx1234freey@gmail.com

---

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Supported Email Formats](#supported-email-formats)
- [Quick Start](#quick-start)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
  - [Configuration](#configuration)
  - [Usage (CLI & Web Dashboard)](#usage-cli--web-dashboard)
- [Project Structure](#project-structure)
- [Documentation](#documentation)
- [Security](#security)
- [License](#license)

---

## Overview

`linked-suite` connects directly to your Gmail account via IMAP (`imap-tools`), monitors a configurable list of trusted content senders — pre-configured by default with:

- `unionprogrammers3@gmail.com`
- `devtlaks@gmail.com`

Whenever any monitored sender delivers an email, `linked-suite` automatically:

1. Opens the incoming email (non-destructively by default; tracked in SQLite so no message is processed twice).
2. Downloads all post images, videos, and document/carousel PDF attachments into organized local storage (`data/media/`).
3. Runs a **multi-strategy smart content parser** built specifically for real-world Arabic & English LinkedIn content emails (handling plain text, RTL HTML cards, `.txt`/`.md` attachments, single & per-post Arabic RTL PDFs, mojibake repair, Markdown cleanup, and automatic first-comment link extraction).
4. Deduplicates resent emails using normalized SHA-256 content fingerprints.
5. Schedules every extracted post into collision-free future publishing slots (respecting timezone, daily caps, and minimum gaps).
6. Publishes scheduled posts automatically to LinkedIn (with media/document uploads and optional automatic first comment) via **Playwright** or the **Official LinkedIn REST API**.

---

## Key Features

- **Default + Dynamic Sender Management:** Pre-seeded with `unionprogrammers3@gmail.com` and `devtlaks@gmail.com`; add, disable, enable, or remove any sender via `.env`, CLI, or Web UI.
- **Built on `imap-tools`:** Full Gmail IMAP SSL support including localized/Arabic Gmail labels (e.g., `INBOX`, `المنشورات`, `منشورات المستودعات`).
- **Smart 6-Pattern + Generic Email Parser:**
  - Single-post plain text with manual instruction header & first-comment link extraction (`devtlaks`).
  - Multi-post RTL HTML card bundles with per-post banners, PDF attachments, and first comments (`devtlaks`).
  - Attached `.txt` and `.md` multi-post bundles with Markdown-to-LinkedIn cleanup (`unionprogrammers3`).
  - Single multi-post & per-post Arabic RTL PDF text extraction using coordinate-sorted `PyMuPDF` span reconstruction (`unionprogrammers3`).
  - Inline multi-post emails (`--- Post 1 ---`, `المنشور الأول:`, etc.).
  - Magic-byte file detection (`PNG`, `JPEG`, `WEBP`, `PDF`, `MP4`) even when emails tag attachments as `application/octet-stream`.
  - Automatic double/triple-encoded UTF-8 mojibake repair.
- **Content-Source vs. Carousel PDF Intelligence:** Distinguishes text-only source PDFs (`linkedin_posts.pdf`) from visual LinkedIn carousel/document PDFs (`attachment.pdf`, `post-1-launch-attachment.pdf`).
- **Collision-Free Auto-Scheduler (`APScheduler`):** Schedules into optimal daily windows (default `09:00`, `14:00`, `19:30` `Asia/Riyadh`) with daily caps, minimum intervals, and exponential-backoff retries.
- **Dual LinkedIn Publisher Backends:**
  - **Playwright Browser Automation** (using `LINKEDIN_EMAIL` + `LINKEDIN_PASSWORD` with persistent cookie session reuse & safe 2FA/checkpoint detection).
  - **Official LinkedIn REST API** (optional, when `LINKEDIN_ACCESS_TOKEN` + `LINKEDIN_PERSON_URN` are provided).
- **Rich CLI + RTL Arabic/English FastAPI Web Dashboard:** Manage senders, inspect downloaded images/PDFs, trigger Gmail sync, edit/reschedule/cancel posts, and monitor publish status.

---

## Supported Email Formats

| Pattern | Source Example | Extracted Output |
|---|---|---|
| `devtlaks_single_text` | Plain text with instructions header + divider + `image.png` + `attachment.pdf` | 1 post + image + carousel PDF + first-comment URL |
| `devtlaks_html_cards` | RTL HTML cards (`المنشور 1..3`) + `post-{N}-banner.png` + `post-{N}-attachment.pdf` | 3 posts paired 1-to-1 with banners, PDFs, and first comments |
| `attached_text_or_markdown` | Cover email + `all_posts.txt` / `linkedin_posts*.md` + 3 PNGs | 3 cleaned LinkedIn posts paired with images 1..3 |
| `attached_per_post_pdfs` | Cover email + `linkedin_post_1..3.pdf` + 3 PNGs | 3 RTL-reconstructed posts paired with images 1..3 |
| `attached_bundle_pdf` | Cover email + `linkedin_posts*.pdf` + 3 PNGs | 3 RTL-reconstructed posts paired with images 1..3 |
| `inline_multi_post` | Inline Arabic/English multi-post body + 3 PNGs | 3 posts paired with images 1..3 |
| `generic_single_post` | Any custom sender email + media/PDFs | 1 cleaned post with all downloaded media |

---

## Quick Start

### Prerequisites

- Python **3.10+**
- Gmail account with **2-Step Verification** enabled and a [Gmail App Password](https://myaccount.google.com/apppasswords)
- LinkedIn account credentials (or LinkedIn OAuth API token)

### Installation

```bash
git clone https://github.com/Alqudimi/linked-suite.git
cd linked-suite

python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

pip install -e .
playwright install --with-deps chromium
```

### Configuration

Copy `.env.example` to `.env` and fill in your credentials (never commit `.env`):

```bash
cp .env.example .env
```

Key environment variables:

```env
EMAIL_APP=your-email@gmail.com
EMAIL_APP_PASSWORD=xxxx-xxxx-xxxx-xxxx
GMAIL_SENDERS=unionprogrammers3@gmail.com,devtlaks@gmail.com

LINKEDIN_EMAIL=your-linkedin-email@example.com
LINKEDIN_PASSWORD=your-linkedin-password

SCHEDULE_TIMEZONE=Asia/Riyadh
POSTING_TIMES=09:00,14:00,19:30
MAX_POSTS_PER_DAY=3
MIN_GAP_MINUTES=180
```

### Usage (CLI & Web Dashboard)

```bash
# 1. Inspect monitored senders (defaults pre-loaded)
linked-suite senders list
linked-suite senders add someone@example.com --name "Partner"

# 2. List Gmail folders (supports Arabic labels)
linked-suite folders

# 3. Sync Gmail, download media & attachments, and auto-schedule posts
linked-suite sync
linked-suite sync --folder "منشورات المستودعات" --limit 10

# 4. Inspect the scheduled queue and individual posts
linked-suite queue list
linked-suite queue show 1
linked-suite queue reschedule 1 "2026-12-20 14:00"

# 5. Verify LinkedIn session & test dry-run publish
linked-suite linkedin check
linked-suite publish 1 --dry-run

# 6. Run continuous background automation daemon (sync + publish)
linked-suite run --poll-minutes 15

# 7. Launch the RTL Arabic/English Web Dashboard
linked-suite web --port 8080
```

---

## Project Structure

```text
linked-suite/
├── pyproject.toml                 # Package config & CLI entry point
├── requirements.txt               # Pinned runtime dependencies
├── .env.example                   # Environment variable template
├── src/linked_suite/
│   ├── config.py                  # Settings & default senders loader
│   ├── models.py                  # Pydantic data models
│   ├── cli.py                     # Typer + Rich CLI
│   ├── gmail/
│   │   ├── fetcher.py             # imap-tools Gmail IMAP fetcher & media downloader
│   │   ├── parser.py              # Smart 6-pattern + generic email parser
│   │   └── text_utils.py          # RTL Arabic PDF extractor, mojibake repair, magic-byte detector
│   ├── storage/
│   │   └── db.py                  # SQLite persistence (senders, processed emails, queue, sync runs)
│   ├── scheduler/
│   │   ├── slot_allocator.py      # Collision-free timezone-aware slot allocator
│   │   ├── pipeline.py            # Gmail -> Parse -> Deduplicate -> Schedule orchestrator
│   │   └── daemon.py              # APScheduler continuous automation daemon
│   ├── linkedin/
│   │   ├── base.py                # Publisher interface & DryRunPublisher
│   │   ├── playwright_publisher.py# Chromium browser automation + session persistence
│   │   ├── api_publisher.py       # Optional Official LinkedIn REST API publisher
│   │   └── factory.py             # Backend selector
│   └── web/
│       └── app.py                 # FastAPI REST API & Arabic/English RTL dashboard
├── tests/                         # Automated pytest suite
└── docs/                          # Bilingual documentation (EN + AR)
```

---

## Documentation

| Document | Language | Purpose |
|---|---|---|
| [README.md](README.md) | English | Project overview and quick start |
| [README_AR.md](README_AR.md) | العربية | الدليل الشامل بالعربية |
| [docs/GUIDE.md](docs/GUIDE.md) | English | Complete step-by-step user manual |
| [docs/GUIDE_AR.md](docs/GUIDE_AR.md) | العربية | الدليل الكامل خطوة بخطوة |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | English | System architecture & parser design |
| [docs/API.md](docs/API.md) | English | FastAPI REST API & CLI reference |
| [docs/SETUP.md](docs/SETUP.md) | English | Detailed environment setup |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | EN + AR | Common issues & fixes |

---

## Security

- Never commit `.env`, `data/`, `*.db`, or `linkedin_session.json` — all are excluded in `.gitignore`.
- Use a dedicated **Gmail App Password** rather than your main Google password.
- See [SECURITY.md](SECURITY.md) for private vulnerability reporting.

---

## License

Distributed under the **MIT License**. See [LICENSE](LICENSE) for full details.

```text
MIT License — Copyright (c) 2026 Abdulaziz mohammed Alqudimi
```

---

<div align="center">

Made with ❤️ by **[Abdulaziz mohammed Alqudimi](https://github.com/Alqudimi)** (`Alqudimi`) · abodx1234freey@gmail.com

</div>
