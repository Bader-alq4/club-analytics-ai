# Club Analytics AI

> **Note for anyone reviewing this repo:** this is a public showcase copy of a private
> project, Next Up Intelligence, that I built and still maintain for a real youth sports
> club. It was prepared from that original codebase in one pass, with club-specific
> details and real data replaced by the invented sample data below.

An enrollment and retention dashboard for a youth sports club, with a question-answering
assistant. It turns a club's TeamSnap registration exports into numbers leadership can
trust: how many players are enrolled, how that compares with last year, and who came
back, who's new, who aged out, and who didn't re-register.

Everything here runs on made-up sample data; no real player, parent, or club ever
appears in this repository.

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

## Screenshots

More in [docs/walkthrough.md](docs/walkthrough.md), captioned, covering every screen.

| | |
|---|---|
| ![Dashboard headline numbers](docs/screenshots/dashboard-headline.jpg) | ![Division comparison](docs/screenshots/comparison-divisions.jpg) |
| Headline numbers for the latest season | Year-over-year comparison by division |
| ![Returning players breakdown](docs/screenshots/returning-breakdown-awaiting-review.jpg) | ![Import complete](docs/screenshots/import-complete.jpg) |
| Returning, aged out, re-registered | A season imported, with its real warnings |
| ![A verified Ask answer](docs/screenshots/ask-verified-answer.jpg) | |
| The assistant answering with sources, every number checked before it's shown | |

## Results

Numbers from the [sample data](sample_data), four made-up seasons, confirmed against the
app's own code, not typed by hand:

- Enrollment: Spring 2025 had 23 players, Fall 2025 had 17, Spring 2026 had 18, Fall 2026
  had 17.
- Retention (re-registered, aged-out players excluded): 70.0% for Spring 2025, 70.6% for
  Fall 2025, 93.3% for Spring 2026.
- Fall 2026 held steady against Fall 2025 (17 enrolled both seasons) while two divisions
  stopped running and two started, a case the comparison view calls out explicitly rather
  than averaging away.
- The sample data also exercises the parts of the app that don't show up in a single
  number: a cross-season match the owner needs to confirm by hand (a birthdate that
  disagreed between two files), a duplicate registration caught and warned about during
  import, and a registration excluded from enrollment because its status was Incomplete.

## Privacy by design

The data is about minors. Names and birthdates live in exactly one restricted table;
everything else uses an anonymous ID. The dashboard shows totals, with names available
only on request for three follow-up lists. The assistant never sees names or birthdates:
its functions can't read them, and tests check every request sent to the model. This
public repository takes that further: it ships only invented sample data, and nothing
that touches a real club's exports is included.

## Running it

```bash
# Database (Docker)
docker compose up -d db

# Backend (needs a .env; see below for Google sign-in, OPENAI_API_KEY is optional)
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

Import the sample seasons to see a populated dashboard:

```bash
cd backend
.venv/bin/python scripts/import_csv.py --file ../sample_data/Spring2025.csv --type Spring --year 2025
.venv/bin/python scripts/import_csv.py --file ../sample_data/Fall2025.csv --type Fall --year 2025
.venv/bin/python scripts/import_csv.py --file ../sample_data/Spring2026.csv --type Spring --year 2026
.venv/bin/python scripts/import_csv.py --file ../sample_data/Fall2026.csv --type Fall --year 2026
```

More about what that data shows, including the pending-match and duplicate-warning
cases, in [sample_data/README.md](sample_data/README.md).

### Setting up your own Google sign-in

There's no login bypass here: signing in goes through a real Google OAuth app, which
means you need one of your own.

1. In the [Google Cloud Console](https://console.cloud.google.com/), create a project
   (or use an existing one), then go to **APIs & Services → OAuth consent screen**.
   Choose **External**, fill in an app name and your email, and save. You don't need to
   submit it for verification; an unverified app works fine for personal use.
2. On the consent screen's **Test users** tab, add the Google account(s) you'll sign in
   with. Google only allows sign-ins from accounts on this list until the app is
   verified, which is expected and is the first of this app's two sign-in gates.
3. Go to **APIs & Services → Credentials**, create an **OAuth client ID** of type
   **Web application**. Add `http://localhost:5173` as an authorized redirect URI (match
   whatever port the frontend actually runs on).
4. Put the generated client ID and secret in your `.env` as `GOOGLE_CLIENT_ID` and
   `GOOGLE_CLIENT_SECRET`, along with a `SESSION_SECRET_KEY` (any long random string) and
   your `DATABASE_URL`.
5. Add your own email with `scripts/add_user.py` (see **Running it** above), the app's
   own `users` table is the second gate: being a Google test user alone isn't enough.

Without `OPENAI_API_KEY` set, the Ask tab shows a clear "not configured" message rather
than failing; everything else works normally.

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
sample_data/        made-up CSVs for running the app without real data
docs/               screenshots and a captioned walkthrough
```
