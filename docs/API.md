# API & CLI Reference — linked-suite

## CLI Commands (`linked-suite`)

| Command | Description |
|---|---|
| `linked-suite version` | Show version and developer info |
| `linked-suite folders` | List available Gmail IMAP folders/labels |
| `linked-suite senders list` | List monitored Gmail senders |
| `linked-suite senders add <email> [--name ...]` | Add a monitored sender |
| `linked-suite senders enable/disable/remove <email>` | Toggle or remove a monitored sender |
| `linked-suite sync [--folder ...] [--sender ...] [--limit N] [--dry-run]` | Fetch new emails, download media, parse & schedule posts |
| `linked-suite queue list [--status ...] [--sender ...]` | List scheduled/published/failed posts |
| `linked-suite queue show <id>` | Inspect full post content, media paths, PDF & first comment |
| `linked-suite queue reschedule <id> "YYYY-MM-DD HH:MM"` | Change scheduled publish time |
| `linked-suite queue cancel/delete <id>` | Cancel or delete a post |
| `linked-suite publish <id> [--dry-run]` | Immediately publish a single post |
| `linked-suite publish-due [--dry-run]` | Publish all currently due posts |
| `linked-suite linkedin check` | Verify LinkedIn session/credentials safely |
| `linked-suite linkedin login [--headed]` | Interactive login saving `data/linkedin_session.json` |
| `linked-suite run [--poll-minutes 15] [--dry-run]` | Run continuous automated sync + publish daemon |
| `linked-suite web [--host 0.0.0.0] [--port 8080]` | Launch FastAPI Web Dashboard & REST API |

## FastAPI REST API Endpoints

Start the server with `linked-suite web --port 8080`.

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Arabic/English RTL Web Dashboard |
| `GET` | `/api/health` | Health check & version |
| `GET` | `/api/stats` | Queue & ingestion summary metrics |
| `GET` | `/api/senders` | List monitored Gmail senders |
| `POST` | `/api/senders` | Add monitored sender (`{"email": "...", "name": "..."}`) |
| `PATCH` | `/api/senders/{email}?enabled=true\|false` | Enable/disable sender |
| `DELETE` | `/api/senders/{email}` | Delete sender |
| `GET` | `/api/posts?status=...&sender=...` | List posts with media & local schedule timestamps |
| `GET` | `/api/posts/{id}` | Retrieve full post details |
| `PATCH` | `/api/posts/{id}` | Edit title, content, first comment, schedule time, or status |
| `DELETE` | `/api/posts/{id}` | Delete post |
| `POST` | `/api/sync` | Trigger Gmail IMAP sync & auto-scheduling |
| `POST` | `/api/posts/{id}/publish?dry_run=true\|false` | Trigger publish (or dry-run validation) |
| `GET` | `/media/{relative_path}` | Serve downloaded post images & PDFs |

---

Maintained by [Abdulaziz mohammed Alqudimi](https://github.com/Alqudimi) (`Alqudimi`) · abodx1234freey@gmail.com
