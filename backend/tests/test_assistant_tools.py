"""The assistant's tool layer: what the model may call and exactly what it gets back.

Uses the three fake matching seasons (see test_retention.py for who is in them).
"""

import csv
import inspect
import json
from datetime import datetime
from pathlib import Path

import pytest

import app.assistant.tools as tools_module
from app.assistant.tools import TOOLS, ToolError, ToolResult, run_tool, tool_definitions
from app.comparison import get_season_comparison
from app.enrollment import get_enrollment_summary
from app.matching import persist_all_matches
from app.models import User
from app.retention import get_returning_summary

FIXTURES_DIR = Path(__file__).parent / "fixtures"
OWNER = User(email="owner@example.com", role="owner", is_active=True)
DIRECTOR = User(email="director@example.com", role="director", is_active=True)


@pytest.fixture()
def matched(three_seasons_imported):
    persist_all_matches(three_seasons_imported)
    return three_seasons_imported


def call(db, name, arguments="{}", user=DIRECTOR):
    return run_tool(db, user, name, arguments)


def season_args(season):
    return json.dumps({"season": season})


def every_tool_output(db) -> list[str]:
    outputs = [call(db, "list_seasons").model_dump_json()]
    for season in ["Spring 2025", "Fall 2025", "Spring 2026"]:
        for name in ["get_enrollment_summary", "compare_seasons", "get_returning_summary"]:
            outputs.append(call(db, name, season_args(season)).model_dump_json())
    return outputs


def fixture_people() -> tuple[set[str], set[str]]:
    """Every fake name and birthdate in the fixture files, in every spelling we might emit."""
    names, birthdates = set(), set()
    for path in FIXTURES_DIR.glob("matching_season_*.csv"):
        with path.open(newline="") as f:
            for row in csv.DictReader(f):
                full = row["Participant"].strip()
                names.add(full)
                names.update(part for part in full.split() if len(part) > 2)
                if row.get("Birthdate"):
                    raw = row["Birthdate"].strip()
                    birthdates.add(raw)
                    birthdates.add(datetime.strptime(raw, "%m/%d/%Y").date().isoformat())
    return names, birthdates


# What the model is offered


def test_only_the_four_approved_tools_exist():
    assert set(TOOLS) == {
        "list_seasons",
        "get_enrollment_summary",
        "compare_seasons",
        "get_returning_summary",
    }


def test_both_roles_are_offered_every_tool():
    assert len(tool_definitions(OWNER)) == len(tool_definitions(DIRECTOR)) == 4


def test_tool_definitions_are_strict_function_schemas():
    for definition in tool_definitions(DIRECTOR):
        assert definition["type"] == "function"
        assert definition["strict"] is True
        params = definition["parameters"]
        assert params["type"] == "object"
        assert params["additionalProperties"] is False
        assert params["required"] == list(params["properties"])

    by_name = {d["name"]: d for d in tool_definitions(DIRECTOR)}
    assert by_name["list_seasons"]["parameters"]["properties"] == {}
    assert by_name["compare_seasons"]["parameters"]["properties"] == {"season": {"type": "string"}}


# Results match the backend


def test_list_seasons_is_in_calendar_order(matched):
    result = call(matched, "list_seasons")

    assert isinstance(result, ToolResult)
    assert result.season is None
    assert result.data == {"seasons_oldest_first": ["Spring 2025", "Fall 2025", "Spring 2026"]}


def test_enrollment_matches_the_backend_and_is_labelled(matched):
    result = call(matched, "get_enrollment_summary", season_args("Spring 2025"))
    backend = get_enrollment_summary(matched, "Spring 2025")

    assert result.tool == "get_enrollment_summary"
    assert result.season == "Spring 2025"
    assert result.as_of == backend["last_updated"] is not None
    assert result.data == {
        "season": "Spring 2025",
        "total_enrolled": backend["total_enrolled"],
        "by_division": backend["by_division"],
    }


def test_comparison_matches_the_backend(matched):
    result = call(matched, "compare_seasons", season_args("Spring 2026"))
    backend = get_season_comparison(matched, "Spring 2026")

    assert result.data["comparable_season"] == "Spring 2025"
    assert result.data["comparable_season_as_of"] == get_enrollment_summary(
        matched, "Spring 2025"
    )["last_updated"]
    assert result.data["totals"] == {
        "label": "Enrolled",
        "prior": backend.totals.prior,
        "current": backend.totals.current,
        "change": backend.totals.change,
        "change_pct": backend.totals.change_pct,
    }
    assert len(result.data["divisions"]) == len(backend.divisions)
    assert result.data["composition"]["new"] == backend.composition.new


def test_comparison_with_nothing_a_year_earlier_says_so(matched):
    data = call(matched, "compare_seasons", season_args("Fall 2025")).data

    assert data["comparable_season"] is None
    assert data["comparable_season_as_of"] is None
    assert data["totals"]["prior"] is None
    assert data["totals"]["change_pct"] is None


def test_returning_matches_the_backend(matched):
    for season in ["Spring 2025", "Fall 2025", "Spring 2026"]:
        data = call(matched, "get_returning_summary", season_args(season)).data
        backend = get_returning_summary(matched, season)
        for field, value in data.items():
            if field == "came_back_after_gap_in":
                assert value == backend.came_back_after_gap_in
            else:
                assert value == getattr(backend, field), (season, field)


def test_unknowable_numbers_stay_null(matched):
    earliest = call(matched, "get_returning_summary", season_args("Spring 2025")).data
    latest = call(matched, "get_returning_summary", season_args("Spring 2026")).data

    assert earliest["returning"] is None and earliest["new"] is None
    assert latest["reregistered"] is None and latest["retention_rate"] is None


# Bad calls are refused, and nothing runs


def test_unknown_tool_is_refused(matched):
    for name in ["get_player_lists", "import_csv", "run_sql", ""]:
        result = call(matched, name)
        assert isinstance(result, ToolError)
        assert result.error == "unknown_tool"


def test_made_up_season_is_refused_with_the_real_list(matched):
    result = call(matched, "get_enrollment_summary", season_args("Summer 2025"))

    assert isinstance(result, ToolError)
    assert result.error == "unknown_season"
    assert "Spring 2025, Fall 2025, Spring 2026" in result.message


@pytest.mark.parametrize(
    "arguments",
    ["not json", "{}", '{"season": 2025}', '{"season": "Spring 2025", "include_names": true}'],
)
def test_bad_arguments_are_refused(matched, arguments):
    result = call(matched, "get_returning_summary", arguments)

    assert isinstance(result, ToolError)
    assert result.error == "invalid_arguments"


def test_a_role_without_access_is_refused(matched):
    stranger = User(email="x@example.com", role="viewer", is_active=True)

    assert tool_definitions(stranger) == []
    assert call(matched, "list_seasons", user=stranger).error == "not_allowed"


# Privacy


def test_no_fixture_name_or_birthdate_appears_in_any_tool_output(matched):
    names, birthdates = fixture_people()
    assert names and birthdates  # the check below would be meaningless otherwise
    for output in every_tool_output(matched):
        for value in names | birthdates:
            assert value not in output


def test_no_payment_or_contact_fields_appear_in_any_tool_output(matched):
    for output in every_tool_output(matched):
        lowered = output.lower()
        for word in ["payment", "balance", "order", "email", "registrant", "guardian", "birth"]:
            assert word not in lowered


def test_the_tool_layer_never_touches_identities_or_name_lists():
    source = inspect.getsource(tools_module)
    code = source.split('"""', 2)[2]  # skip the module docstring, which names what's excluded
    for forbidden in ["ParticipantIdentity", "get_player_lists", "participant_identities"]:
        assert forbidden not in code
