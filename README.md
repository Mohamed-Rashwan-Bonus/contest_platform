# Programming Competition Platform

A Django web app for running timed, team-based programming competitions. The server controls the contest clock, team sessions, question assignment, draft storage, scoring, final submission, and the leaderboard. The interface is in Arabic (RTL).

![Contest login page](docs/screenshots/login.png)

## Features

- Teams sign in with a unique team code; a new login replaces the old session.
- Questions are assigned once per team and stay fixed. The default plan is 10 questions per team: 4 easy, 4 medium, and 2 hard.
- Scoring: easy = 1 point, medium = 2 points, hard = 3 points. Wrong or empty answers score zero.
- Server-controlled clock with **pause / resume**; final submission is blocked while paused.
- Answers are saved in the browser (IndexedDB) and synced to the server as a draft.
- Final submission returns a server receipt; late submissions are accepted for 30 seconds and marked as late.
- Leaderboard sorted by score, then by earliest receipt time.
- Correct answers stay on the server and are never sent to contestants.
- Organizer dashboard: questions, teams, contest controls, CSV / Excel exports, and activity log.
- Question bank import from CSV (a template is available in the dashboard).

## Tech Stack

| Part | Tools |
| --- | --- |
| Backend | Python, Django 5, Waitress, WhiteNoise |
| Database | PostgreSQL 16 (SQLite for local and small LAN use) |
| Frontend | HTML, CSS, JavaScript (Arabic RTL, local fonts) |
| Deploy | Docker Compose, Dockerfile |

## Quick Start

**Windows:** double-click `run.bat`. It creates a virtual environment, installs the requirements, applies migrations, asks for an admin account, and starts the server.

Manual setup:

```powershell
py -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

- Contestant page: <http://localhost:8000/>
- Operations dashboard: <http://localhost:8000/dashboard/>
- Django admin: <http://localhost:8000/admin/>

## Run for an Event (LAN)

- **Docker (recommended):** with Docker Desktop running, double-click `start.bat`. It starts PostgreSQL and the app, detects your LAN IP, and creates the first admin account.
- **Without Docker:** use `serve.bat` (Windows) or `./serve.sh` for a small LAN event on SQLite.
- Never expose this server directly to the public internet. See `docs/operations.md` for production settings.

## Project Structure

```text
contest/                    Django project settings and URLs
core/                       contest app: models, services, views, templates, static files
docs/                       full guide, rules, architecture, operations
scripts/                    LAN setup, load test, PostgreSQL backup and restore
sample_questions.csv        example question bank
Dockerfile / docker-compose.yml
start.bat / run.bat / serve.bat / backup.bat
```

## Tests

```bash
python manage.py test
```

Before a real event, read the event-readiness checklist in `docs/GUIDE.md`.

## Documentation

- [docs/GUIDE.md](docs/GUIDE.md) — full guide: rules, routes, data flow, security, and event checklist
- [docs/requirements.md](docs/requirements.md) — contest requirements (Arabic)
- [docs/architecture.md](docs/architecture.md) — architecture and data model (Arabic)
- [docs/operations.md](docs/operations.md) — deployment and operations (Arabic)

## License

MIT — see [LICENSE](LICENSE).
