"""POST /assistant/ask: the assistant's only endpoint.

In order: signed in (owner or director) -> assistant configured -> under today's limit ->
no player name anywhere in the text -> ask the model -> log tokens and cost -> answer.
Chat history isn't stored: the browser sends the conversation's earlier turns along.
"""

import os
from functools import cache
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.assistant.answer import ShownAnswer
from app.assistant.guard import contains_player_name
from app.assistant.loop import HistoryTurn, Outcome, ask
from app.assistant.model import ModelClient, OpenAIModelClient
from app.assistant.usage import (
    app_timezone,
    prices_from_environment,
    questions_today,
    record_blocked_question,
    record_request,
)
from app.auth import require_user
from app.db import DbSession
from app.models import User

DEFAULT_DAILY_LIMIT = 30
MAX_QUESTION_LENGTH = 1000
MAX_HISTORY_SENT = 20  # the loop only uses the most recent few

BLOCKED_NAME = (
    "Your question looks like it includes a player's name. The assistant only works with "
    "totals, so nothing was sent. Remove the name and ask again."
)

router = APIRouter(prefix="/assistant")


@cache
def _client_from_environment() -> ModelClient | None:
    return OpenAIModelClient.from_environment()


def get_model_client() -> ModelClient | None:
    """A dependency, so tests can swap in a fake model."""
    return _client_from_environment()


def daily_limit() -> int:
    return int(os.environ.get("ASSISTANT_DAILY_LIMIT") or DEFAULT_DAILY_LIMIT)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    history: list[HistoryTurn] = Field(default_factory=list, max_length=MAX_HISTORY_SENT)

    @field_validator("question")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question can't be blank")
        return value


class AskResponse(BaseModel):
    outcome: Outcome | Literal["blocked_name"]
    verified: bool
    answer: ShownAnswer
    questions_left_today: int


def _all_text(body: AskRequest) -> list[str]:
    """Everything in the request that would be sent to the model."""
    texts = [body.question]
    for turn in body.history:
        texts.append(turn.question)
        answer = turn.answer
        texts += [fact.statement for fact in answer.facts]
        texts += answer.possible_explanations + answer.limitations + answer.recommended_actions
        if answer.could_not_answer:
            texts.append(answer.could_not_answer)
    return texts


@router.post("/ask", response_model=AskResponse)
def ask_question(
    body: AskRequest,
    db: DbSession,
    user: Annotated[User, Depends(require_user)],
    client: Annotated[ModelClient | None, Depends(get_model_client)],
):
    if client is None:
        raise HTTPException(status_code=503, detail="The assistant isn't set up yet.")

    limit = daily_limit()
    used = questions_today(db, user, app_timezone())
    if used >= limit:
        raise HTTPException(
            status_code=429,
            detail=f"You've asked {limit} questions today, the daily limit. It resets at midnight.",
        )

    if contains_player_name(db, _all_text(body)):
        record_blocked_question(db, user, client.model)
        return AskResponse(
            outcome="blocked_name",
            verified=False,
            answer=ShownAnswer(
                facts=[],
                possible_explanations=[],
                limitations=[],
                recommended_actions=[],
                could_not_answer=BLOCKED_NAME,
            ),
            questions_left_today=limit - used,
        )

    result = ask(db, user, body.question, body.history, client)
    record_request(db, user, result, prices_from_environment())
    return AskResponse(
        outcome=result.outcome,
        verified=result.checked.verified,
        answer=result.checked.answer,
        questions_left_today=max(limit - used - 1, 0),
    )
