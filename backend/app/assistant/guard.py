"""Stops a question that contains a player's name before anything is sent to OpenAI.

The model never sees names, but a person could type one ("Did ... come back?"). This
check runs on our own server, against the names already stored, and only answers yes or
no: it never says which name matched, so nothing about a player leaks back either.

What counts as a name in the text: the stored full name, its first and last name alone
(skipping middle names), or last name then first name. Case, accents, and punctuation
don't matter. Known gap: a first name on its own isn't blocked, because common first
names would block ordinary questions. The screen also asks people not to type names.
"""

import re
import unicodedata
from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.models import ParticipantIdentity


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    no_apostrophes = re.sub(r"['’`]", "", without_accents.lower())
    return " ".join(re.sub(r"[^a-z0-9]+", " ", no_apostrophes).split())


def _forms(full_name: str) -> set[str]:
    tokens = _normalize(full_name).split()
    if len(tokens) < 2:
        return set()
    first, last = tokens[0], tokens[-1]
    return {" ".join(tokens), f"{first} {last}", f"{last} {first}"}


def name_forms(db: Session) -> set[str]:
    """Every searchable form of every stored name. Built per request; it's a few hundred."""
    forms: set[str] = set()
    for raw, clean in db.query(ParticipantIdentity.full_name_raw, ParticipantIdentity.full_name_clean):
        forms |= _forms(raw) | _forms(clean)
    return forms


def contains_player_name(db: Session, texts: Iterable[str]) -> bool:
    forms = name_forms(db)
    if not forms:
        return False
    for text in texts:
        padded = f" {_normalize(text)} "
        if any(f" {form} " in padded for form in forms):
            return True
    return False
