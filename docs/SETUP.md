# Detailed Environment Setup — linked-suite

## Prerequisites

- Python **3.10+** (`python3 --version`)
- Git (`git --version`)
- Gmail account with **2-Step Verification** enabled and an **App Password** created at https://myaccount.google.com/apppasswords
- LinkedIn account credentials (`LINKEDIN_EMAIL`, `LINKEDIN_PASSWORD`) or LinkedIn OAuth API token

## Installation

```bash
git clone https://github.com/Alqudimi/linked-suite.git
cd linked-suite

python3 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate

pip install --upgrade pip
pip install -e ".[dev]"

# Install Chromium for Playwright LinkedIn publishing
playwright install --with-deps chromium
```

## Environment Variables (`.env`)

Copy `.env.example` to `.env` and fill in your credentials:

```bash
cp .env.example .env
```

Supported variables:

- `EMAIL_APP` (or `GMAIL_EMAIL`): Gmail address receiving post emails
- `EMAIL_APP_PASSWORD` (or `GMAIL_APP_PASSWORD`): 16-character Gmail App Password
- `GMAIL_SENDERS`: Comma-separated sender addresses (default: `unionprogrammers3@gmail.com,devtlaks@gmail.com`)
- `IMAP_FOLDERS`: Comma-separated Gmail folders/labels (default: `INBOX`; supports Arabic folders like `المنشورات`)
- `LINKEDIN_EMAIL` / `LINKEDIN_PASSWORD`: LinkedIn account credentials for Playwright publisher
- `LINKEDIN_BACKEND`: `auto` | `playwright` | `api` | `dry_run`
- `SCHEDULE_TIMEZONE`: IANA timezone (default: `Asia/Riyadh`)
- `POSTING_TIMES`: Comma-separated 24-hour times (default: `09:00,14:00,19:30`)
- `MIN_GAP_MINUTES`: Minimum gap between posts (default: `180`)
- `MAX_POSTS_PER_DAY`: Maximum posts scheduled per day (default: `3`)

> Never commit `.env`, `data/`, `*.db`, or `data/linkedin_session.json`.

## Verification

```bash
pytest -v
linked-suite senders list
linked-suite sync --limit 3 --dry-run
```

---

Maintained by [Abdulaziz mohammed Alqudimi](https://github.com/Alqudimi) (`Alqudimi`) · abodx1234freey@gmail.com
