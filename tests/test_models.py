"""Session recovery and lesson eligibility rules independent of HTTP routes."""
from datetime import datetime, timedelta, timezone

import pytest

from app.models import Lesson, load_user


@pytest.mark.parametrize("identifier", [None, "not-an-integer", "999999"])
def test_invalid_or_deleted_session_users_are_anonymous(app, identifier):
    with app.app_context():
        assert load_user(identifier) is None


@pytest.mark.parametrize("offset,expected", [
    (timedelta(microseconds=-1), False),
    (timedelta(), True),
])
def test_confirmation_becomes_available_at_the_scheduled_instant(monkeypatch, offset, expected):
    scheduled = datetime(2027, 1, 2, 12)
    monkeypatch.setattr("app.models.utcnow", lambda: (scheduled + offset).replace(tzinfo=timezone.utc))
    lesson = Lesson(status="scheduled", scheduled_at=scheduled)
    assert lesson.can_confirm is expected


@pytest.mark.parametrize("participant,confirmed", [(1, True), (2, False), (3, False)])
def test_confirmation_belongs_to_the_named_participant(participant, confirmed):
    lesson = Lesson(teacher_id=1, learner_id=2, teacher_confirmed_at=datetime(2027, 1, 2))
    assert lesson.has_confirmed(participant) is confirmed


def test_a_pending_request_can_be_cancelled():
    assert Lesson(status="requested").can_cancel


def test_a_learner_confirmation_prevents_cancellation_but_still_needs_the_teacher(monkeypatch):
    scheduled = datetime(2027, 1, 2, 12)
    monkeypatch.setattr("app.models.utcnow", lambda: scheduled.replace(tzinfo=timezone.utc))
    lesson = Lesson(
        teacher_id=1, learner_id=2, requested_by_id=2, status="scheduled",
        scheduled_at=scheduled, learner_confirmed_at=scheduled,
    )
    assert not lesson.can_cancel
    assert lesson.awaits_confirmation_from(1)
    assert not lesson.awaits_confirmation_from(2)
    assert not lesson.awaits_confirmation_from(3)
