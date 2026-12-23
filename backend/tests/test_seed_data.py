from app.models import Division, DivisionMapping
from app.seed_data import REAL_DIVISIONS, seed_divisions


def test_seed_divisions_creates_all_real_divisions(db_session):
    # db_session already ran seed_divisions once, via conftest.
    names = {d.name for d in db_session.query(Division).all()}
    assert names == set(REAL_DIVISIONS)
    assert db_session.query(DivisionMapping).count() == len(REAL_DIVISIONS)


def test_seed_divisions_is_idempotent(db_session):
    # Running it again on an already-seeded database creates nothing new.
    result = seed_divisions(db_session)

    assert result["created"] == []
    assert len(result["skipped"]) == len(REAL_DIVISIONS)
    assert db_session.query(Division).count() == len(REAL_DIVISIONS)
