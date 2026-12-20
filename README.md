# SCAR IG PANEL

A modern, lightweight, multi-account Instagram messaging and group management panel built with **Python Flask**, **SQLAlchemy** (PostgreSQL + SQLite fallback), **Fernet encryption at rest**, **CSRF protection**, and **Server-Sent Events (SSE)** live console streaming. Designed to deploy cleanly on **Render Web Services**.

---

## Key Features

- **Dark Responsive Dashboard**: Obsidian/slate professional theme with sidebar navigation, mobile drawer, KPI stats, loading states, custom confirmation modals, and toast notifications.
- **Panel Security & Authentication**: First-run `/setup` admin account creation (or optional `ADMIN_USERNAME`/`ADMIN_PASSWORD` env vars), `scrypt` password hashing, session fixation protection, idle timeout, secure cookie flags, CSP headers, and session-bound CSRF validation on all state-changing API calls.
- **Multi-Account Management**: Connect multiple Instagram accounts using:
  1. Official **Graph API Access Token** (`meta_graph` adapter)
  2. **Session ID** (`instagrapi` optional adapter)
  3. **Username & Password** (`instagrapi` optional adapter)
  Credentials are encrypted with Fernet at rest and redacted from all logs and API responses.
- **Strictly Isolated Per-Account Settings**: Every account owns an independent `AccountSettings` record (message text, message delay, rename delay, custom group name, cooldown after N messages, cooldown duration, max requests/minute, UTC schedule window, single/multi target modes, and auto-stop on error).
- **Group Management**:
  - **Single Group**: Manual thread ID validation, optional group details lookup, batch manual entry (`id,name`), and quick single-group messaging/rename controls.
  - **Multi Group**: Prominent **`GC FETCH`** button with defensive payload normalization, live search, Select All / Deselect All, separate saved selections for Messaging and Rename.
- **Task Manager**: Thread-safe background orchestrator with duplicate prevention, interruptible delays/cooldowns, clean stop & Stop All controls, and startup recovery for orphaned tasks.
- **Docked LIVE CONSOLE**: Real-time SSE event stream at the bottom of the dashboard with auto-scroll toggle, level filters, Clear Logs button, timestamps, account usernames, HTTP status codes, and automatic secret redaction.
- **Honest Error Handling**: Zero silent retries and zero fake success responses. Expired sessions, permission denials, rate limits, security challenges, and unsupported operations immediately halt tasks and surface actionable reconnect instructions.

---

## Integration Architecture & Evaluation

| Integration | Status | Connection Methods | Notes |
|---|---|---|---|
| **Instagram Graph API** (`meta_graph`) | Built-in | `graph_api` (OAuth token) | Official Meta API for Professional (Business/Creator) accounts. Supports session check, conversation fetch, details, and messaging. Group renaming is **not** exposed by Meta's API and explicitly returns `NOT_SUPPORTED`. |
| **Instagrapi SDK** (`instagrapi`) | Optional | `session_id`, `credentials` | Dynamically detected if installed. Not bundled by default in `requirements.txt`. Security challenges and auth errors immediately stop tasks. |
| **WebSocket / MQTT** | Excluded | — | Not interchangeable with the official Graph API; dashboard live logs use SSE instead. |
| **Private GraphQL** | Excluded | — | Undocumented endpoints are brittle and omitted for compliance and stability. |
| **Private Mobile API** | Excluded | — | Direct reverse-engineered mobile calls are omitted. |
| **Playwright** | Excluded | — | Omitted to keep Render deployments lightweight without heavy Chromium binaries. |

---

## Project Structure

```
app.py                  # Flask factory, WSGI entrypoint, health check, graceful shutdown
config.py               # Environment-based configuration & DB URL normalization
database.py             # SQLAlchemy engine (PostgreSQL pool / SQLite WAL)
models/                 # PanelUser, IGAccount, AccountSettings, IGGroup, Task, MessageLog, ConsoleEvent
security/               # Fernet encryption, redaction, CSRF, auth decorators, validators
integrations/           # Base contract, meta_graph, optional instagrapi, evaluation registry
logging_system/         # Thread-safe EventBus with DB persistence + SSE streaming
account_manager/        # Account lifecycle, verification, reconnect, isolated settings
group_manager/          # Manual validation, defensive GC FETCH, selection persistence
messaging/              # Single & multi-group messaging engine
rename_manager/         # Separate single & multi-group rename engine
task_manager/           # Duplicate-safe background task manager & shutdown hooks
services/               # Dashboard KPI stats & operation history queries
routes/                 # HTML pages & REST/SSE API blueprints
templates/              # Jinja2 templates (base, auth, dashboard shell)
static/                 # CSS styles & modular JS (api, auth, console, app)
tests/                  # Automated pytest suite covering core requirements
Procfile                # Render start command
render.yaml             # Render Blueprint (Web Service + PostgreSQL)
```

---

## Local Development

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` (optional locally; SQLite fallback and dev keys auto-initialize in `instance/`):
   ```bash
   cp .env.example .env
   ```
3. Run the server:
   - **Development**:
     ```bash
     python app.py
     ```
   - **Windows WSGI**:
     ```bash
     python -m waitress --host=0.0.0.0 --port=5000 app:app
     ```
4. Open the app URL shown in your terminal, complete first-run admin setup on `/setup`, and sign in.

---

## Deploying to Render

### Option 1: Render Blueprint (`render.yaml`)
1. Push this repository to GitHub/GitLab.
2. In Render Dashboard, click **New → Blueprint** and select the repo.
3. Render automatically provisions the **Web Service** (`scar-ig-panel`) and **PostgreSQL Database** (`scar-ig-db`), generates `SECRET_KEY` and `ENCRYPTION_KEY`, and wires `DATABASE_URL`.

### Option 2: Manual Web Service
- **Build Command**: `pip install -r requirements.txt`
- **Start Command**:
  ```bash
  gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 120
  ```
  > Note: `--workers 1 --threads 8` keeps the in-process `TaskManager` and SSE `EventBus` unified within one process while serving concurrent dashboard requests and live streams reliably. The plain command `gunicorn app:app --bind 0.0.0.0:$PORT` also starts the app cleanly.
- **Health Check Path**: `/health`
- **Required Environment Variables**:
  - `SECRET_KEY` — long random string
  - `ENCRYPTION_KEY` — Fernet key or strong passphrase (do **not** rotate without re-encrypting stored accounts)
  - `DATABASE_URL` — PostgreSQL connection string from Render PostgreSQL
  - `SESSION_COOKIE_SECURE` — `true` (HTTPS)

---

## Running Tests

```bash
python -m pytest -v
```
