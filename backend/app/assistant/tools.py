"""The only functions the assistant's model may call.

Each tool wraps an existing, tested backend function and returns counts only. Two kinds
of Pydantic model sit around every tool:

- An input model: the model's arguments are parsed with extra fields forbidden, and the
  season must exist, so a made-up season or argument is refused before any query runs.
- An output model that works as an allowlist: only the fields listed here are passed on.
  If a backend function later gains a field (a name, a payment amount), it is dropped
  here unless someone adds it on purpose.

Name lists (`get_player_lists`), imports, previews, matching review, and anything about
users are deliberately not tools. Nothing in this package reads participant identities.
"""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.orm import Session

from app.comparison import get_season_comparison
from app.enrollment import get_enrollment_summary, list_seasons
from app.models import User
from app.retention import get_returning_summary

ALL_ROLES = frozenset({"owner", "director"})


# Inputs


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Input):
    pass


class SeasonInput(_Input):
    season: str


# Outputs (allowlists)


class _Output(BaseModel):
    model_config = ConfigDict(extra="ignore", from_attributes=True)


class SeasonsOutput(_Output):
    seasons_oldest_first: list[str]


class EnrollmentOutput(_Output):
    season: str
    total_enrolled: int
    by_division: dict[str, int]


class ChangeOutput(_Output):
    label: str
    prior: int | None
    current: int | None
    change: int | None
    change_pct: float | None


class CompositionOutput(_Output):
    back_from_comparable: int
    returning_from_other_seasons: int
    new: int
    awaiting_review: int


class MoversOutput(_Output):
    biggest_gain: list[ChangeOutput]
    biggest_drop: list[ChangeOutput]
    started: list[str]
    stopped: list[str]


class ComparisonOutput(_Output):
    season: str
    comparable_season: str | None
    comparable_season_as_of: str | None
    totals: ChangeOutput | None
    divisions: list[ChangeOutput]
    genders: list[ChangeOutput]
    composition: CompositionOutput | None
    movers: MoversOutput | None


class CameBackInOutput(_Output):
    season: str
    count: int


class ReturningOutput(_Output):
    season: str
    enrolled: int | None
    returning: int | None
    new: int | None
    returning_awaiting_review: int | None
    reregistered: int | None
    next_season: str | None
    reregistered_next_season: int | None
    reregistered_after_gap: int | None
    came_back_after_gap_in: list[CameBackInOutput] | None
    aged_out: int | None
    did_not_reregister: int | None
    retention_awaiting_review: int | None
    retention_rate: float | None
    in_last_u18_year: int | None
    ages_out_after: str | None
    matching_current: bool


# Envelopes returned to the model


class ToolResult(BaseModel):
    tool: str
    season: str | None
    as_of: str | None  # when the season's data was last imported
    data: dict


class ToolError(BaseModel):
    tool: str
    error: str  # unknown_tool | not_allowed | invalid_arguments | unknown_season
    message: str


# The tools


def _as_of(db: Session, season: str) -> str | None:
    return get_enrollment_summary(db, season)["last_updated"]


def _list_seasons(db: Session, args: NoInput) -> tuple[None, BaseModel]:
    return None, SeasonsOutput(seasons_oldest_first=list_seasons(db))


def _enrollment(db: Session, args: SeasonInput) -> tuple[str, BaseModel]:
    return args.season, EnrollmentOutput.model_validate(get_enrollment_summary(db, args.season))


def _comparison(db: Session, args: SeasonInput) -> tuple[str, BaseModel]:
    result = get_season_comparison(db, args.season)
    data = asdict(result)
    data["comparable_season_as_of"] = (
        _as_of(db, result.comparable_season) if result.comparable_season else None
    )
    return args.season, ComparisonOutput.model_validate(data)


def _returning(db: Session, args: SeasonInput) -> tuple[str, BaseModel]:
    return args.season, ReturningOutput.model_validate(asdict(get_returning_summary(db, args.season)))


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[_Input]
    run: Callable[[Session, _Input], tuple[str | None, BaseModel]]
    allowed_roles: frozenset[str] = ALL_ROLES


TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in [
        Tool(
            "list_seasons",
            "Names of every season on record, oldest first (Spring before Fall in the same "
            "year). Call this first if you are not sure a season exists.",
            NoInput,
            _list_seasons,
        ),
        Tool(
            "get_enrollment_summary",
            "Enrolled players in one season (unique people with a complete registration) "
            "and the count per division. Divisions not listed did not run that season.",
            SeasonInput,
            _enrollment,
        ),
        Tool(
            "compare_seasons",
            "One season compared with the same season a year earlier (Spring with the "
            "previous Spring, Fall with the previous Fall): totals, divisions, Boys and "
            "Girls, biggest changes, divisions that started or stopped running, and where "
            "this season's players came from. change_pct is null when there is nothing "
            "to compare with.",
            SeasonInput,
            _comparison,
        ),
        Tool(
            "get_returning_summary",
            "Returning and new players in one season, and what happened next: "
            "re-registered for a later season, aged out of U18, or did not re-register. "
            "Retention rate = re-registered / (enrolled - aged out). Null means unknown "
            "(no earlier season, or no later season yet). matching_current false means "
            "the numbers may be out of date.",
            SeasonInput,
            _returning,
        ),
    ]
}


def _parameters_schema(model: type[BaseModel]) -> dict:
    schema = model.model_json_schema()
    schema.pop("title", None)
    for prop in schema.get("properties", {}).values():
        prop.pop("title", None)
    schema["required"] = list(schema.get("properties", {}))
    schema["additionalProperties"] = False
    return schema


def tool_definitions(user: User) -> list[dict]:
    """The tools this user's assistant may call, in OpenAI's function tool format."""
    return [
        {
            "type": "function",
            "name": tool.name,
            "description": tool.description,
            "parameters": _parameters_schema(tool.input_model),
            "strict": True,
        }
        for tool in TOOLS.values()
        if user.role in tool.allowed_roles
    ]


def run_tool(db: Session, user: User, name: str, arguments: str) -> ToolResult | ToolError:
    """Run one tool call from the model. Never raises for a bad call: the error goes back
    to the model as data so it can correct itself or say it can't answer."""
    tool = TOOLS.get(name)
    if tool is None:
        return ToolError(tool=name, error="unknown_tool", message=f"There is no tool named {name}.")
    if user.role not in tool.allowed_roles:
        return ToolError(tool=name, error="not_allowed", message="This user may not use this tool.")

    try:
        args = tool.input_model.model_validate(json.loads(arguments or "{}"))
    except (json.JSONDecodeError, ValidationError) as exc:
        return ToolError(tool=name, error="invalid_arguments", message=str(exc).splitlines()[0])

    if isinstance(args, SeasonInput):
        seasons = list_seasons(db)
        if args.season not in seasons:
            return ToolError(
                tool=name,
                error="unknown_season",
                message=f"No season named {args.season!r}. Seasons on record: {', '.join(seasons)}.",
            )

    season, output = tool.run(db, args)
    return ToolResult(
        tool=name,
        season=season,
        as_of=_as_of(db, season) if season else None,
        data=output.model_dump(),
    )
