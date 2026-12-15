"""Profile form boundary cases independent of requests and database state."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.profile_forms import (
    TIMEZONE_NAMES, TIMEZONE_OPTIONS, validate_profile_account,
    validate_profile_details, zone_label,
)


def test_a_parseable_but_noncanonical_birthday_is_rejected():
    user = SimpleNamespace(bio=None, date_of_birth=None, country_code=None, timezone=None)
    _, changes, errors = validate_profile_details({"date_of_birth": "20000412"}, user)
    assert "date_of_birth" in errors
    assert changes["date_of_birth"] is None
    assert user.date_of_birth is None


def test_a_maximum_length_answer_returns_changes_without_mutating_the_account():
    user = SimpleNamespace(security_question_id=1)
    question = SimpleNamespace(id=2)
    values, changes, errors = validate_profile_account(
        {"security_question_id": " 0002 ", "security_answer": "a" * 255},
        user, [SimpleNamespace(id=1), question],
    )
    assert not errors
    assert values == {"security_question_id": "2"}
    assert changes == {"security_question": question, "security_answer": "a" * 255}
    assert user.security_question_id == 1


@pytest.mark.parametrize("name,offset,expected", [
    ("-03", -180, "GMT-3"),
    ("+0500", 300, "GMT+5"),
    ("+0530", 330, "GMT+5:30"),
])
def test_numeric_zone_names_are_readable_gmt_offsets(name, offset, expected):
    when = datetime(2027, 1, 2, tzinfo=timezone(timedelta(minutes=offset), name))
    assert zone_label(when) == expected


def test_timezone_menu_uses_canonical_names_but_accepts_saved_aliases():
    assert "America/Argentina/Buenos_Aires" in TIMEZONE_OPTIONS
    assert "America/Buenos_Aires" not in TIMEZONE_OPTIONS
    assert "America/Buenos_Aires" in TIMEZONE_NAMES
    assert "UTC" in TIMEZONE_OPTIONS
