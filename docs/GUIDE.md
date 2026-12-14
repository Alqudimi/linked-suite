# Complete Guide — linked-suite

> Step-by-step user manual for **linked-suite**. Arabic version: [GUIDE_AR.md](GUIDE_AR.md)

## 1. What linked-suite Does

`linked-suite` automates your entire Gmail-to-LinkedIn content workflow:

1. Connects to your Gmail mailbox via `imap-tools` over IMAP SSL.
2. Monitors your configured senders — pre-seeded by default with `unionprogrammers3@gmail.com` and `devtlaks@gmail.com` (and editable at any time).
3. Downloads images, videos, and LinkedIn document/carousel PDFs into `data/media/`.
4. Extracts clean LinkedIn post texts, hashtags, and first-comment URLs across 6+ real email layouts (plain text instructions, RTL HTML card bundles, `.txt`/`.md` attachments, single & per-post Arabic RTL PDFs, inline multi-post emails, and generic emails).
5. Deduplicates resent emails using SHA-256 content fingerprints.
6. Automatically schedules posts into collision-free future publishing slots in SQLite (`data/linked_suite.db`).
7. Publishes scheduled posts automatically to LinkedIn via **Playwright** (with persistent session reuse & auto first-comment) or the **Official LinkedIn REST API**.

## 2. Installation

```bash
git clone https://github.com/Alqudimi/linked-suite.git
cd linked-suite
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
playwright install chromium
```

## 3. Configuration

```bash
cp .env.example .env
```

Edit `.env` with your Gmail App Password (`EMAIL_APP`, `EMAIL_APP_PASSWORD`) and LinkedIn credentials (`LINKEDIN_EMAIL`, `LINKEDIN_PASSWORD`).

## 4. Daily Commands

```bash
# View or manage monitored senders
linked-suite senders list
linked-suite senders add author@example.com --name "Author"

# Fetch new emails, download media & auto-schedule posts
linked-suite sync

# Inspect scheduled queue
linked-suite queue list
linked-suite queue show 1
linked-suite queue reschedule 1 "2026-12-20 14:00"

# Verify LinkedIn session & test dry-run
linked-suite linkedin check
linked-suite publish 1 --dry-run

# Run continuous scheduler daemon (Gmail poll + LinkedIn publish)
linked-suite run --poll-minutes 15

# Launch Arabic/English Web Dashboard
linked-suite web --port 8080
```

---

Maintained by [Abdulaziz mohammed Alqudimi](https://github.com/Alqudimi) (`Alqudimi`) · abodx1234freey@gmail.com
