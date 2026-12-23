# Sample data

Four made-up seasons for a fictional club, in the same format TeamSnap exports. No real
player ever appears here; every name, email, and birthdate is invented.

Import them in order (each creates or updates a season and re-runs cross-season
matching):

```bash
cd backend
.venv/bin/python scripts/import_csv.py --file ../sample_data/Spring2025.csv --type Spring --year 2025
.venv/bin/python scripts/import_csv.py --file ../sample_data/Fall2025.csv --type Fall --year 2025
.venv/bin/python scripts/import_csv.py --file ../sample_data/Spring2026.csv --type Spring --year 2026
.venv/bin/python scripts/import_csv.py --file ../sample_data/Fall2026.csv --type Fall --year 2026
```

Or import them one at a time from the app's Upload page, signed in as the owner role.

## What this data shows

Four seasons and about 75 registrations were used (not just a handful) so the dashboard
has enough players per division to look like a real club, and so the data exercises
nearly every rule the app enforces, not just a flat player list:

- **Returning, new, and re-registered**, at every season boundary
- **Re-registering after skipping a season** (Ines Kowalski: Spring 2025, no Fall 2025,
  back in Spring 2026)
- **Aging out, confirmed rather than just flagged**: Owen Bennett, Maya Lindqvist, and
  Victor Nguyen all play U18 in Spring 2026 and don't come back; importing Fall 2026 is
  what turns their "last U18 year" flag into a confirmed "aged out"
- **Did not re-register**, without aging out (several players across Spring 2025 and
  Fall 2025)
- **Two pending cross-season matches for the owner to review**: Hassan Malik is missing
  a birthdate in one season's file (a `birthdate_missing` match), and Emily Carter's
  Spring 2026 file has her birthdate a year off from every other season (a
  `birthdate_mismatch`, the same real-world data-entry slip the real club has seen).
  Run `scripts/review_matches.py run` then `review` after importing to see both, and
  `decide <match_id> confirm` (or `reject`) to resolve them.
- **A duplicate-participant-in-one-file warning**: Amara Diallo appears twice under two
  Registration IDs in the Fall 2026 file. The importer still saves both rows, prints a
  warning, and counts her once toward enrollment.
- **An Incomplete registration excluded from enrolled counts**: Priya Okonkwo's Fall
  2026 row has `Status = Incomplete` and is imported but never counted as enrolled.
- **Divisions starting and stopping** in both directions across the four seasons, and
  the biggest gainers/droppers in each comparison
- **A same-type comparison in both directions**: Spring 2026 vs Spring 2025, and now
  Fall 2026 vs Fall 2025 too (with only three seasons there was no prior Fall to compare
  against; the fourth season fixes that)
- **Last U18 year planning** shown in two different seasons as the roster turns over

After importing all four, Fall 2026 has the most complete picture: a full season-over-
season comparison, confirmed aged-out players, and new players replacing them.
