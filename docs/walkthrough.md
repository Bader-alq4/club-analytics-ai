# Walkthrough

Screenshots of the running app, taken against the [sample data](../sample_data), not
real club data. See the main [README](../README.md) for what the app does and how to run
it yourself.

## Dashboard

![Fall 2026 headline numbers](screenshots/dashboard-headline.jpg)

The headline strip for the most recent season: enrolled, change from the same season a
year earlier, returning players, and retention. Retention shows N/A here because Fall
2026 is the latest season on record, next season's re-registrations aren't known yet.

![Spring 2026 headline numbers](screenshots/dashboard-spring2026-headline.jpg)

The same strip for an earlier season, where retention can be calculated: 93% of players
who could have come back did.

## Comparison and returning players

![Fall 2026 division comparison](screenshots/comparison-divisions.jpg)

Fall 2026 against Fall 2025, division by division: biggest gain, biggest drop, which
divisions started or stopped running, and the full table underneath.

![Spring 2026 returning breakdown](screenshots/returning-breakdown-awaiting-review.jpg)

The returning/new/aged-out/did-not-re-register breakdown, including the "Awaiting
review: 1" badge for a cross-season match the owner hasn't confirmed yet (a birthdate
mismatch between two files, one of the two pending-match scenarios built into the sample
data).

![Aged out names for Spring 2026](screenshots/returning-aged-out-names.jpg)

The one exception to "totals only": a "Show names" toggle that reveals who aged out
(Owen Bennett, Victor Nguyen, Maya Lindqvist), each with their division. It only ever
shows aged-out, did-not-re-register, and last-U18-year lists, nowhere else in the app.

![Last U18 year names for Fall 2026](screenshots/returning-last-u18-year.jpg)

The same exception, for the next season's planning list: players in their final
eligible U18 year.

## Importing a season

![Import form, empty](screenshots/import-form-empty.jpg)

The import form before a file is chosen. A season is always named from its type and
year, never a typed name, so a typo can't create a duplicate season.

![Import preview: updating an existing season](screenshots/import-preview-update-existing.jpg)

As soon as a valid type and year are entered, the app checks whether that season already
exists. Spring 2026 does, so re-importing it would update the 18 registrations already
saved, never duplicate them.

![Import preview: creating a new season](screenshots/import-preview-new-season.jpg)

Entering a season that doesn't exist yet shows the opposite preview, so it's clear
before upload whether this creates something new.

![Import complete](screenshots/import-complete.jpg)

The result after a real import: rows added/updated, birthdates backfilled, cross-season
matching re-run, and any warnings worth a look, here, a genuine duplicate-participant
warning the importer caught on its own.

## Ask (the assistant)

![A verified answer with sources](screenshots/ask-verified-answer.jpg)

A real question answered by the real assistant, each fact traced back to the tool and
season it came from. Every number shown here passed a verification check before being
displayed; an answer that fails verification is never shown at all.

![Explanations and recommended actions](screenshots/ask-explanations-actions.jpg)

The same answer's other two sections: possible explanations (framed as things to look
into, not conclusions) and recommended actions, both clearly separated from the verified
facts above them.

![The player-name privacy guard](screenshots/ask-name-blocked.jpg)

A question containing a player's name is blocked before it ever reaches the model. The
assistant only ever works with totals, never individual players, by design.
