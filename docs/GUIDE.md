# Programming Competition Platform

A Django web application for running timed, team-based programming competitions. The server owns the contest clock, team sessions, question assignment, draft storage, scoring, final submission, and leaderboard. The interface is Arabic (RTL) and serves its CSS, JavaScript, and fonts locally.

## Contents

- [Features and contest rules](#features-and-contest-rules)
- [Project structure](#project-structure)
- [Requirements](#requirements)
- [Run locally](#run-locally)
- [Run on a local area network](#run-on-a-local-area-network)
- [Run with Docker Compose](#run-with-docker-compose)
- [Administration workflow](#administration-workflow)
- [HTTP routes](#http-routes)
- [Data flow and reliability](#data-flow-and-reliability)
- [Security, caching, and operations](#security-caching-and-operations)
- [Tests and event-readiness checks](#tests-and-event-readiness-checks)

## Features and contest rules

- Teams sign in with a unique team code. A new login replaces that team's previous active session.
- Questions are assigned once per team and remain fixed. The default contest plan is 10 questions per team: 4 easy, 4 medium, and 2 hard. The allocator balances question usage across teams.
- Correct answers score 1 point for easy, 2 for medium, and 3 for hard. Incorrect or blank answers score zero.
- The server decides contest state and remaining time. Pausing freezes the clock; final submission is blocked while paused, but draft saving remains available.
- The browser stores answer selections in IndexedDB (with a localStorage fallback) and periodically syncs a draft to the server. A final submission is not confirmed until the server returns its receipt.
- Submissions are accepted for up to 30 seconds after the deadline and marked late. After the grace period, the server rejects them; an organizer can accept the latest server-side draft.
- The leaderboard sorts by score, then by earliest server receipt. It is cached for 180 seconds and can be refreshed by an administrator.
- Correct-answer keys are kept on the server and are not included in the contestant question payload.

## Project structure

```text
.
├── contest/                         # Django project configuration
│   ├── settings.py                  # Environment, database, security, static files
│   ├── urls.py                      # Root, contest API, dashboard, and admin URL routing
│   └── wsgi.py                      # WSGI entry point
├── core/                            # Contest application
│   ├── admin.py                     # Django Admin registrations and read-only log
│   ├── apps.py                      # App startup and SQLite WAL setup
│   ├── models.py                    # Config, Question, Team, Assignment, Draft, Submission, ActivityLog
│   ├── services.py                  # Assignment, validation, scoring, submissions, leaderboard, CSV import
│   ├── views.py                     # Contestant APIs, admin APIs, exports, HTML views
│   ├── tests.py                     # Django application tests
│   ├── management/commands/         # CLI import and team-generation commands
│   ├── migrations/                  # Database schema and organizer/grace migrations
│   ├── templates/                   # Contestant and dashboard HTML
│   └── static/core/                 # CSS, JS, local fonts, and logos
├── docs/
│   ├── requirements.md              # Approved requirements and rules
│   ├── architecture.md              # Architecture, data model, request flow
│   └── operations.md                # Deployment, backups, and readiness
├── scripts/
│   ├── backup-postgres.sh           # PostgreSQL custom-format backup (Linux/macOS)
│   ├── lan_ctl.py                   # Host CPU/RAM caps, .env bootstrap, health & admin check
│   ├── load_test_lan.py             # Staged concurrent LAN load test script
│   └── restore-postgres-test.sh     # Restore to a separate test database
├── Dockerfile                       # Production image (Django, Waitress, WhiteNoise)
├── docker-compose.yml               # PostgreSQL 16 and web application with resource caps
├── requirements.txt                 # Python dependencies
├── start.bat                        # One-command Windows Docker LAN launcher & admin bootstrap
├── backup.bat                       # One-command Windows PostgreSQL backup
├── run.bat / run.sh                 # Development setup and launch
├── serve.bat / serve.sh             # Waitress launch for local/LAN use
├── sample_questions.csv             # Example question bank
└── manage.py                        # Django management entry point
```

### Main Django models

- `Config`: singleton contest settings, schedule, duration, grace period, pause state, and leaderboard visibility.
- `Question`: prompt, optional code, four choices, answer key, category, difficulty, and active flag.
- `Team`: name, login code, active session token, start time, extra time, and last-seen timestamp.
- `Assignment`: fixed question-to-team mapping and display position.
- `Draft`: latest server-side answer map for one team.
- `Submission`: immutable final answer map, score, server receipt, submission time, and late/admin flags.
- `ActivityLog`: administrative action history.

## Requirements

- Python 3.10 or newer for direct local execution.
- Docker Desktop with Docker Compose for the PostgreSQL Compose deployment.
- A modern browser for IndexedDB and the responsive RTL interface.
- For event LAN use: a host computer, Wi-Fi router/access points, and a private network that allows clients to reach the host.

Dependencies are listed in `requirements.txt`: Django, Waitress, WhiteNoise, psycopg, and openpyxl.

## Run locally

### Development

On Windows, double-click `run.bat`. On Linux/macOS, run `./run.sh`. These scripts create a virtual environment, install requirements once, apply migrations, prompt to create the first Django superuser, and start Django's development server on port 8000.

- Contestant page: `http://localhost:8000/`
- Operations dashboard: `http://localhost:8000/dashboard/`
- Django Admin: `http://localhost:8000/admin/`

The development server is for development and rehearsal, not the final event server.

### Waitress local/LAN server

After the development setup has created `.venv`, run `serve.bat` on Windows or `./serve.sh` on Linux/macOS. It runs Waitress with `DEBUG=0`, applies migrations, collects static files, and listens on `0.0.0.0:8000`. If no secret key exists, it creates `.secret_key` locally. These scripts explicitly allow SQLite for isolated LAN usage.

Set `ALLOWED_HOSTS` to the exact hostnames/IPs that clients will use. Do not expose this server directly to the public internet.

## Run on a local area network

1. Connect the host computer to the event router by Ethernet when possible.
2. Connect student devices to the same protected Wi-Fi/LAN. Disable guest/client isolation if it blocks device-to-host traffic.
3. Find the host's LAN IPv4 address and add it to `ALLOWED_HOSTS` before starting the server.
4. Allow inbound TCP port 8000 through Windows Firewall for the private event network only.
5. Start `serve.bat`; participants open `http://<host-lan-ip>:8000/`.
6. Sign in to the dashboard at `http://<host-lan-ip>:8000/dashboard/`.

Use a WPA2/WPA3 password and a dedicated event network. Keep the host awake and plugged in. Rehearse with the actual router and representative participant devices. A single Wi-Fi router's client capacity and throughput depend on its model and venue; do not infer 100-client readiness from a successful local start.

## Run with Docker Compose

### One-command Windows LAN launch (`start.bat`)

On Windows with Docker Desktop running, run `start.bat`. It checks Docker Desktop, detects host CPU cores and available RAM, caps container resources at **85% CPU** and **80% of available/total RAM** (split across `web` and `db`), auto-generates `.env` secrets and detected LAN IPv4 `ALLOWED_HOSTS`, starts PostgreSQL 16 and Waitress, waits for `/api/health`, prompts interactively to create the first admin superuser if none exists, prints the student LAN URL and scoped Windows Firewall command, and opens `http://localhost:8000/dashboard/`.

Run `backup.bat` before and after the event to create a custom-format PostgreSQL dump in `backups/`.

### Manual Docker Compose

1. Copy `.env.example` to `.env`.
2. Set a long random `SECRET_KEY`, a strong URL-safe `DB_PASSWORD`, exact `ALLOWED_HOSTS`, and `CSRF_TRUSTED_ORIGINS` if using HTTPS.
3. Start the stack: `docker compose up --build -d`.
4. Create the first administrator: `docker compose exec web python manage.py createsuperuser`.
5. View logs with `docker compose logs -f web db`; stop with `docker compose down`.

Compose runs PostgreSQL 16 and the Django/Waitress web container. PostgreSQL data persists in the `postgres_data` volume. This deployment expects PostgreSQL when `DEBUG=0`; do not use the local SQLite LAN scripts as a substitute for this configuration. Never commit `.env`, secrets, database files, or backups.

## Administration workflow

1. Add questions with CSV import, or use Django Admin.
2. Create teams from the dashboard or `python manage.py make_teams`; distribute the generated team codes securely.
3. Review contest duration, question count, schedule, question bank, and teams.
4. Start, pause/resume, or end the contest from the dashboard. Sensitive dashboard actions require confirmation and are recorded.
5. Publish the leaderboard after review. Export results as CSV or Excel.

The full administrator is a Django superuser. Operational organizers must be staff users in the `contest_organizers` group. They can operate the contest but cannot change core settings, import questions, create teams, or reset contest data.

### Question CSV format

Required headers: `text,code,a,b,c,d,correct`. Optional headers: `category,difficulty`.

- `correct` accepts A/B/C/D or 1/2/3/4.
- `difficulty` is 1 (easy), 2 (medium), or 3 (hard).
- `code`, `category`, and `difficulty` may be empty.
- Exact duplicate questions are skipped. Invalid rows are reported; import is performed atomically.

The dashboard provides a downloadable template at `/dashboard/questions_template.csv`.

## HTTP routes

| Route | Purpose |
| --- | --- |
| `/` | Contestant application |
| `GET /api/health` | Database and service health check |
| `POST /api/login` | Team-code login |
| `GET /api/state` | Contest/team state and assigned questions |
| `POST /api/start` | Start the team's contest session |
| `POST /api/draft` | Save the team's draft answers |
| `POST /api/submit` | Submit final answers and receive a receipt |
| `GET /api/leaderboard` | Published leaderboard |
| `/dashboard/` | Operations dashboard |
| `/api/admin/overview` | Dashboard status, teams, and recent activity |
| `POST /api/admin/control` | Authorized operations and configuration actions |
| `/dashboard/teams.csv` | Team codes export |
| `/dashboard/assignments.csv` | Team-question assignment export |
| `/dashboard/questions_template.csv` | Question CSV import template |
| `/dashboard/export.csv`, `/dashboard/export.xlsx` | Results exports |
| `/admin/` | Django Admin |

## Data flow and reliability

A team logs in with its code; Django stores the authenticated team ID in a server session. The server assigns questions and returns only prompts and choices. The browser updates its local IndexedDB copy as the student answers, and syncs draft data to the authenticated server session. Final submit is separately validated and scored by the server; successful submission returns a unique receipt. Repeated submissions by the same team are idempotent.

If a student loses connectivity, the current browser UI retains its local answer copy and retries network requests. On return, the student should log in again and the server restores the team session/draft state. Browser storage is device/browser-specific and is not a substitute for the server draft or a final receipt. Do not clear site data during the contest. Validate disconnect/reconnect behavior on the target browsers before event day.

## Security, caching, and operations

- Production mode requires a long random `SECRET_KEY`, explicit `ALLOWED_HOSTS`, and PostgreSQL `DATABASE_URL`. Wildcard hosts are rejected when `DEBUG=0`.
- Django CSRF protection and server-side authorization guard state-changing requests. Correct answers stay server-side.
- Login failure attempts are rate-limited per client IP using `LOGIN_FAIL_LIMIT`; proxy headers are trusted only when configured through `NUM_PROXIES`.
- Activity logs record sensitive administrative actions. CSV exports escape spreadsheet formula prefixes.
- WhiteNoise serves static assets. The leaderboard is cached for 180 seconds using Django's configured file-based cache (`.cache/`). This is a single-app cache, not a shared multi-worker/distributed cache.
- SQLite is enabled in WAL mode for development and explicit isolated LAN use. PostgreSQL is the production database.
- Back up PostgreSQL with `backup.bat` (Windows Docker) or `scripts/backup-postgres.sh`. Test restoration only to a separate database using `scripts/restore-postgres-test.sh`; never point a restore test at production.
- `start.bat` + `scripts/lan_ctl.py` size `web` and `db` CPU/RAM caps (<= 85% CPU, <= 80% available/total RAM) and handle first-run Docker admin bootstrap. `scripts/load_test_lan.py` supports staged concurrent LAN load testing up to 100+ simulated clients.

Environment settings include `DEBUG`, `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `DATABASE_URL`, `DB_PASSWORD`, `ALLOW_SQLITE_PRODUCTION`, `HTTPS`, `NUM_PROXIES`, `LOGIN_FAIL_LIMIT`, `DRAFT_RATE_LIMIT`, `SUBMIT_RATE_LIMIT`, `WEB_CPUS`, `WEB_MEM_LIMIT`, `DB_CPUS`, `DB_MEM_LIMIT`, `WEB_THREADS`, `WEB_CONN_LIMIT`, and `PORT`.

## Tests and event-readiness checks

Run the Django test suite with:

```bash
python manage.py test
```

Before an event, verify migrations, administrator access, team login, draft saves, reconnection, pause/resume, late-submit behavior, idempotent receipts, scoring, exports, and backup restoration. Run a staged load test on the actual host/database/network at the expected peak concurrency (up to 100 devices for a 100-device event). Record response latency, errors, CPU, RAM, and PostgreSQL connections. The README or an app start page must not be treated as proof that an event environment passed those checks.
