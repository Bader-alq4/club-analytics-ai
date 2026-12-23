"""POST /assistant/ask end to end: sign-in, the daily limit, the player-name block, and
logging, with the scripted fake model standing in for OpenAI."""

import inspect
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.assistant import answer as answer_module
from app.assistant import loop as loop_module
from app.assistant import model as model_module
from app.assistant import prompt as prompt_module
from app.assistant import tools as tools_module
from app.assistant.api import BLOCKED_NAME, get_model_client
from app.assistant.guard import _forms, contains_player_name
from app.assistant.model import ModelError
from app.db import get_db
from app.main import app
from app.matching import persist_all_matches
from app.models import AssistantRequest, User
from tests.auth_helpers import fake_login
from tests.test_assistant_loop import FakeModel, answer, answers, calls, fact


def grounded_answer(outputs):
    totals = outputs["c1"]["data"]["totals"]
    return answer(facts=[fact(f"Spring 2026 has {totals['current']} players.", totals["current"], "c1")])


def answering_model():
    return FakeModel(calls(("c1", "compare_seasons", {"season": "Spring 2026"})), answers(grounded_answer))


def model_that_must_not_be_called():
    return FakeModel()  # any call raises: it has no scripted steps


@pytest.fixture()
def db(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    return three_seasons_imported


@pytest.fixture()
def sign_in(db):
    def _sign_in(role="director", model=None, email=None):
        email = email or f"{role}@example.com"
        if db.query(User).filter_by(email=email).one_or_none() is None:
            db.add(User(email=email, role=role, is_active=True))
            db.commit()
        client, _ = fake_login(db, email)
        app.dependency_overrides[get_model_client] = lambda: model
        return client, db.query(User).filter_by(email=email).one()

    yield _sign_in
    app.dependency_overrides.clear()


def post(client, question="How did Spring 2026 compare with Spring 2025?", history=()):
    return client.post("/assistant/ask", json={"question": question, "history": list(history)})


def rows(db):
    return db.query(AssistantRequest).all()


# Who can ask


def test_signed_out_is_refused(db):
    app.dependency_overrides[get_db] = lambda: db
    try:
        response = TestClient(app).post("/assistant/ask", json={"question": "Hi"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 401


@pytest.mark.parametrize("role", ["director", "owner"])
def test_both_roles_get_a_checked_answer(sign_in, db, role):
    client, _ = sign_in(role, answering_model())
    response = post(client)

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "answered"
    assert body["verified"] is True
    assert body["answer"]["facts"][0]["tool"] == "compare_seasons"
    assert body["answer"]["facts"][0]["season"] == "Spring 2026"
    assert "problems" not in response.text


def test_a_deactivated_user_is_refused(sign_in, db):
    client, user = sign_in("director", model_that_must_not_be_called())
    user.is_active = False
    db.commit()
    assert post(client).status_code == 401


def test_without_an_api_key_the_assistant_says_it_is_not_set_up(sign_in):
    client, _ = sign_in("director", None)
    response = post(client)
    assert response.status_code == 503
    assert response.json()["detail"] == "The assistant isn't set up yet."


# What's logged


def test_each_question_is_logged_with_tokens_and_outcome(sign_in, db):
    client, user = sign_in("director", answering_model())
    post(client)

    [row] = rows(db)
    assert row.user_id == user.id
    assert row.outcome == "answered"
    assert row.model == "fake-model"
    assert row.tools_called == ["compare_seasons"]
    assert row.input_tokens == 300 and row.output_tokens == 40


def test_a_model_failure_is_a_plain_message_and_still_logged(sign_in, db):
    def unreachable(items):
        raise ModelError("APITimeoutError")

    client, _ = sign_in("director", FakeModel(unreachable))
    response = post(client)

    assert response.status_code == 200
    assert response.json()["outcome"] == "model_error"
    assert "try again" in response.json()["answer"]["could_not_answer"].lower()
    assert rows(db)[0].outcome == "model_error"


# Input checks


@pytest.mark.parametrize("question", ["", "   ", "x" * 1001])
def test_blank_or_huge_questions_are_refused(sign_in, question):
    client, _ = sign_in("director", model_that_must_not_be_called())
    assert post(client, question).status_code == 422


def test_too_much_history_is_refused(sign_in):
    client, _ = sign_in("director", model_that_must_not_be_called())
    turn = {
        "question": "Earlier?",
        "answer": {
            "facts": [],
            "possible_explanations": [],
            "limitations": [],
            "recommended_actions": [],
            "could_not_answer": "No.",
        },
    }
    assert post(client, history=[turn] * 21).status_code == 422


# The daily limit


def add_logged(db, user, when, outcome="answered"):
    db.add(
        AssistantRequest(
            user_id=user.id,
            created_at=when,
            model="m",
            outcome=outcome,
            rounds=1,
            tools_called=[],
            input_tokens=0,
            cached_tokens=0,
            output_tokens=0,
            reasoning_tokens=0,
            estimated_cost_usd=None,
            latency_ms=0,
        )
    )
    db.commit()


def now_utc():
    return datetime.now(UTC).replace(tzinfo=None)


def test_the_31st_question_of_the_day_is_refused(sign_in, db):
    client, user = sign_in("director", model_that_must_not_be_called())
    for _ in range(30):
        add_logged(db, user, now_utc())

    response = post(client)
    assert response.status_code == 429
    assert "30 questions today" in response.json()["detail"]
    assert len(rows(db)) == 30  # the refused one isn't logged


def test_questions_left_counts_down(sign_in, db):
    client, user = sign_in("director", answering_model())
    for _ in range(5):
        add_logged(db, user, now_utc())
    assert post(client).json()["questions_left_today"] == 24


def test_yesterday_and_blocked_questions_and_other_people_dont_count(sign_in, db):
    client, user = sign_in("director", answering_model())
    other = User(email="owner@example.com", role="owner", is_active=True)
    db.add(other)
    db.commit()
    for _ in range(30):
        add_logged(db, user, now_utc() - timedelta(days=2))
        add_logged(db, user, now_utc(), outcome="blocked_name")
        add_logged(db, other, now_utc())

    assert post(client).status_code == 200


def test_the_limit_is_a_setting(sign_in, db, monkeypatch):
    monkeypatch.setenv("ASSISTANT_DAILY_LIMIT", "2")
    client, user = sign_in("director", model_that_must_not_be_called())
    for _ in range(2):
        add_logged(db, user, now_utc())
    assert post(client).status_code == 429


# Player names never leave the server


@pytest.mark.parametrize(
    "question",
    [
        "Did Jordan Smith come back in Fall 2025?",
        "did jordan smith re-register",
        "What about SMITH, JORDAN?",
        "Is Jórdan Smith in U16 Boys?",
        "Tell me about Morgan White.",
    ],
)
def test_a_question_with_a_player_name_is_blocked_before_the_model(sign_in, db, question):
    client, _ = sign_in("director", model_that_must_not_be_called())
    response = post(client, question)

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "blocked_name"
    assert body["answer"]["could_not_answer"] == BLOCKED_NAME
    assert "Jordan" not in response.text and "Morgan" not in response.text
    [row] = rows(db)
    assert row.outcome == "blocked_name"
    assert row.input_tokens == 0 and float(row.estimated_cost_usd) == 0


def test_a_name_hidden_in_earlier_turns_is_blocked_too(sign_in):
    client, _ = sign_in("director", model_that_must_not_be_called())
    shown = {
        "facts": [],
        "possible_explanations": ["Maybe Taylor Brown moved."],
        "limitations": [],
        "recommended_actions": [],
        "could_not_answer": None,
    }
    in_question = [{"question": "What about Alex Lee?", "answer": {**shown, "possible_explanations": []}}]
    in_answer = [{"question": "Why?", "answer": shown}]

    assert post(client, "And Fall 2025?", in_question).json()["outcome"] == "blocked_name"
    assert post(client, "And Fall 2025?", in_answer).json()["outcome"] == "blocked_name"


def test_ordinary_questions_are_not_blocked(sign_in):
    for question in [
        "How did Spring 2026 compare with Spring 2025?",
        "Why did Jordan basketball numbers drop?",  # a first name alone is a known gap
        "Which divisions grew the most?",
    ]:
        client, _ = sign_in("director", answering_model())
        assert post(client, question).json()["outcome"] != "blocked_name"


def test_name_forms_cover_middle_names_and_reversed_order():
    assert _forms("Mary Ann  O'Brien-Lee") == {"mary ann obrien lee", "mary lee", "lee mary"}
    assert _forms("Prince") == set()  # a single word would block ordinary questions


def test_no_stored_names_means_nothing_is_blocked(db_session):
    assert contains_player_name(db_session, ["Jordan Smith"]) is False


def test_only_the_name_check_reads_names_never_the_model_side():
    for module in [tools_module, answer_module, loop_module, model_module, prompt_module]:
        code = inspect.getsource(module).split('"""', 2)[2]
        assert "ParticipantIdentity" not in code
        assert "app.assistant.guard" not in code
