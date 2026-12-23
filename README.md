# Next Up Intelligence

An internal enrollment and retention dashboard for a youth basketball club, with a
question-answering assistant. It turns the club's TeamSnap registration exports into
numbers leadership can trust: how many players are enrolled, how that compares with last
year, and who came back, who's new, who aged out, and who didn't re-register.

Built as a full-stack app: **Python / FastAPI / PostgreSQL** on the backend, **React /
TypeScript / Vite** on the frontend, invite-only **Google sign-in**, and CI on **GitHub
Actions**.

## What it does

- **Imports TeamSnap CSV exports** safely. Re-importing never duplicates anything
  (registrations are keyed by their TeamSnap ID), a failed import changes nothing, and
  anything ambiguous is flagged instead of guessed. Seasons are chosen as Spring/Fall +
  year instead of a typed name, and the upload page previews whether an import will update
  an existing season or create a new one.
- **Enrollment dashboard:** enrolled players by season and division, Boys vs Girls, and a
  like-for-like comparison with the same season last year (Spring vs Spring, Fall vs
  Fall), including the biggest gains and drops and which divisions started or stopped.
- **Cross-season player matching:** links the same player across seasons by cleaned name
  + birthdate. Confident matches link automatically; close calls go to a small review
  step for a human to confirm, and those decisions are never overwritten.
- **Returning players:** returning vs new, re-registered (the very next season or after a
  gap), aged out, and did not re-register, plus a retention rate that doesn't count
  players who aged out against the club.
- **Honest numbers:** anything that can't be known yet shows as unknown, never a fake
  zero; a division with nobody in it "didn't run" rather than showing 0; every breakdown
  is tested to add up to the enrolled total.
- **Ask tab (assistant):** answers plain-language questions such as "How did Fall 2026
  compare with Fall 2025?" using OpenAI tool calling. The model can only call four
  read-only backend functions and must answer in a fixed format (facts, possible
  explanations, limitations, recommended actions). Before an answer is shown, code checks
  that every number in it was returned by those functions; if one wasn't, the answer is
  withheld. Each fact shows where it came from and how current the data is. Questions
  that contain a player's name are stopped on the server before anything is sent. Token
  use and estimated cost are logged per question, with a daily limit per person.

## Privacy by design

The data is about minors. Names and birthdates live in exactly one restricted table;
everything else uses an anonymous ID. The dashboard shows totals, with names available
only on request for three follow-up lists. Real exports never enter the repository, and
all tests run on made-up data. The assistant never sees names or birthdates: its
functions can't read them, and tests check every request sent to the model.

## Running it

```bash
# Database (Docker)
docker compose up -d db

# Backend (needs a .env with DATABASE_URL, Google OAuth credentials, SESSION_SECRET_KEY,
# and OPENAI_API_KEY for the Ask tab)
cd backend
python -m venv .venv && .venv/bin/pip install -r requirements.txt
set -a && source ../.env && set +a
.venv/bin/alembic upgrade head
.venv/bin/python scripts/seed_divisions.py
.venv/bin/python scripts/add_user.py --email you@example.com --role owner
.venv/bin/python -m uvicorn app.main:app --port 8000

# Frontend (http://localhost:5173)
cd frontend && npm install && npm run dev
```

Import a season from the app's Import page, or from the command line:

```bash
cd backend && .venv/bin/python scripts/import_csv.py --file path/to/export.csv --type Spring --year 2026
```

## Tests and checks

```bash
cd backend && .venv/bin/python -m pytest -q    # backend tests (in-memory SQLite, fake data)
cd backend && .venv/bin/ruff check .           # lint
cd frontend && npm run lint && npm run build   # frontend lint + type-checked build
cd backend && .venv/bin/python scripts/run_evals.py  # real-model evals on fake data (uses OPENAI_API_KEY, costs a few cents)
```

CI runs the tests and lint on every push and pull request. The assistant's tests use a
scripted fake model, so CI needs no API key; the real-model evals run on demand.

## Project layout

```
backend/app/        FastAPI app: importer, enrollment, matching, retention, comparison, auth
backend/app/assistant/  the assistant: tools, answer check, OpenAI loop, name check, cost log
backend/evals/      real-model evaluation cases and scoring
backend/scripts/    CLI tools: import a CSV, review matches, add a user, seed divisions
backend/alembic/    database migrations
backend/tests/      pytest suite with fake fixture CSVs
frontend/src/       React dashboard, comparison, returning players, Ask tab, import page
```
