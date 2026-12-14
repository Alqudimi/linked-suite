# API & CLI Reference — linked-suite

## CLI Commands (`linked-suite`)

| Command | Description |
|---|---|
| `linked-suite version` | Show version and developer info |
| `linked-suite folders` | List available Gmail IMAP folders/labels |
| `linked-suite senders list` | List monitored Gmail senders |
| `linked-suite senders add <email> [--name ...]` | Add a monitored sender |
| `linked-suite senders enable/disable/remove <email>` | Toggle or remove a monitored sender |
| `linked-suite config show \| set <k> <v> \| reset <k>` | View and persist schedule & runtime settings in SQLite |
| `linked-suite sync [--folder ...] [--sender ...] [--limit N] [--dry-run]` | Fetch new emails, download media, parse & schedule posts |
| `linked-suite queue list [--status ...] [--sender ...] [--search ...]` | List/search scheduled/published/failed posts |
| `linked-suite queue show <id>` | Inspect full post content, media paths, attach mode & first comment |
| `linked-suite queue create --content ... [--media ...] [--document ...]` | Manually create and schedule a LinkedIn post |
| `linked-suite queue edit <id> [--title ...] [--content ...] [--attach-mode ...]` | Edit a queued post |
| `linked-suite queue reschedule <id> "YYYY-MM-DD HH:MM"` | Change scheduled publish time |
| `linked-suite queue retry/cancel/delete <id>` | Retry, cancel, or delete a post |
| `linked-suite publish <id> [--dry-run]` | Immediately publish a single post |
| `linked-suite publish-due [--dry-run]` | Publish all currently due posts |
| `linked-suite linkedin status \| check` | Inspect local session file or verify LinkedIn authentication |
| `linked-suite linkedin login [--headed/--headless]` | Interactive login (supports 6-digit email code) saving `data/linkedin_session.json` |
| `linked-suite linkedin import-cookie <li_at>` | Import `li_at` session cookie or JSON export for headless publishing |
| `linked-suite run [--poll-minutes 15] [--dry-run]` | Run continuous automated sync + publish daemon |
| `linked-suite web [--host 0.0.0.0] [--port 8080] [--with-scheduler]` | Launch FastAPI Web Dashboard & REST API (with optional embedded scheduler) |

## FastAPI REST API Endpoints

Start the server with `linked-suite web --port 8080 --with-scheduler`.

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Arabic/English RTL Web Dashboard (5-tab control panel) |
| `GET` | `/api/health` | Health check & version |
| `GET` | `/api/stats` | Queue & ingestion summary metrics |
| `GET` | `/api/senders` | List monitored Gmail senders |
| `POST` | `/api/senders` | Add monitored sender (`{"email": "...", "name": "...", "notes": "..."}`) |
| `PATCH` | `/api/senders/{email}?enabled=true\|false` | Enable/disable sender |
| `DELETE` | `/api/senders/{email}` | Delete sender |
| `GET` | `/api/folders` | Live list of Gmail IMAP folders/labels |
| `GET` | `/api/emails` | Recent processed Gmail emails audit table |
| `GET` | `/api/sync-runs` | History of Gmail sync runs |
| `POST` | `/api/sync` | Trigger Gmail IMAP sync & auto-scheduling |
| `GET` | `/api/posts?status=...&sender=...&search=...` | List/search posts with media URLs & local schedule timestamps |
| `POST` | `/api/posts` | Manually create & schedule a post (multipart with optional image/PDF) |
| `GET` | `/api/posts/{id}` | Retrieve full post details |
| `PATCH` | `/api/posts/{id}` | Edit title, content, first comment, attach mode, schedule time, or status |
| `POST` | `/api/posts/{id}/retry` | Reset retries and re-queue a post into the next free slot |
| `DELETE` | `/api/posts/{id}` | Delete post |
| `POST` | `/api/posts/{id}/publish?dry_run=true\|false` | Trigger publish (or dry-run validation) |
| `GET` / `PATCH` | `/api/config` | View and update persisted schedule & automation settings |
| `GET` | `/api/scheduler/status` | Live background APScheduler status & next run timestamps |
| `POST` | `/api/scheduler/start` / `stop` | Start or stop the embedded background scheduler |
| `GET` | `/api/linkedin/status` | Inspect local LinkedIn session readiness |
| `POST` | `/api/linkedin/check` | Verify LinkedIn session authentication |
| `POST` | `/api/linkedin/import-cookie` | Import `li_at` cookie or JSON export into `data/linkedin_session.json` |
| `GET` | `/media/{relative_path}` | Serve downloaded post images & PDFs |

---

Maintained by [Abdulaziz mohammed Alqudimi](https://github.com/Alqudimi) (`Alqudimi`) · abodx1234freey@gmail.com
