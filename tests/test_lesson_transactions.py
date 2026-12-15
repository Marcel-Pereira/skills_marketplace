"""Domain failures roll back the lesson and every account change together."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import db
from app.lessons import (
    LEARN, accept_lesson, cancel_lesson, confirm_lesson, existing_request,
    lesson_events, lesson_only_chats, request_lesson,
)
from app.models import Lesson, User
from lesson_helpers import balances, now


def _request(people, **changes):
    values = {
        "requester_id": people["learner"], "other_id": people["teacher"],
        "role": LEARN, "skill_id": people["skill"],
        "scheduled_at": now() + timedelta(days=1), "booking_key": str(uuid4()),
    }
    values.update(changes)
    return request_lesson(**values)


def _scheduled_lesson(people):
    lesson = _request(people)
    accept_lesson(lesson.id, people["teacher"])
    lesson.scheduled_at = now() - timedelta(hours=1)
    db.session.commit()
    return lesson


def _snapshot(lesson_id):
    """Read committed lesson state and both account columns changed by transactions."""
    db.session.expire_all()
    lesson_state = db.session.execute(db.select(
        Lesson.status, Lesson.accepted_at, Lesson.teacher_confirmed_at,
        Lesson.learner_confirmed_at, Lesson.completed_at,
    ).where(Lesson.id == lesson_id)).one()
    accounts = db.session.execute(db.select(
        User.id, User.points, User.reserved_points,
    ).order_by(User.id)).all()
    return lesson_state, accounts


@pytest.mark.parametrize("changed_field", [
    "requester_id", "learner_id", "teacher_id", "skill_id", "scheduled_at",
])
def test_booking_key_cannot_be_reused_for_different_details(app, people, changed_field):
    with app.app_context():
        lesson = _request(people)
        details = {
            "requester_id": lesson.requested_by_id, "learner_id": lesson.learner_id,
            "teacher_id": lesson.teacher_id, "skill_id": lesson.skill_id,
            "scheduled_at": lesson.scheduled_at,
        }
        if changed_field == "scheduled_at":
            details[changed_field] += timedelta(hours=1)
        else:
            details[changed_field] += 1000
        before = _snapshot(lesson.id)

        with pytest.raises(ValueError, match="Open the request form again"):
            existing_request(lesson.booking_key, **details)

        assert _snapshot(lesson.id) == before
        assert Lesson.query.count() == 1


def test_domain_request_rejects_booking_with_yourself(app, people):
    with app.app_context():
        with pytest.raises(ValueError, match="Choose another person"):
            _request(people, other_id=people["learner"])

        assert Lesson.query.count() == 0
    assert balances(app, people)["learner"] == (3, 0, 3)


@pytest.mark.parametrize("missing_participant", ["requester_id", "other_id"])
def test_domain_request_requires_both_participants(app, people, missing_participant):
    with app.app_context():
        with pytest.raises(ValueError, match="existing teacher and learner"):
            _request(people, **{missing_participant: 999999})

        assert Lesson.query.count() == 0
    assert balances(app, people)["learner"] == (3, 0, 3)


def test_unrelated_insert_integrity_error_rolls_back_the_reservation(app, people):
    with app.app_context():
        db.session.execute(text("""
            CREATE TRIGGER reject_lesson BEFORE INSERT ON lessons
            BEGIN SELECT RAISE(ABORT, 'lesson insert rejected'); END
        """))
        db.session.commit()

        with pytest.raises(IntegrityError, match="lesson insert rejected"):
            _request(people)

        assert Lesson.query.count() == 0
    assert balances(app, people)["learner"] == (3, 0, 3)


def test_missing_reservation_rolls_back_confirmation_and_teacher_credit(app, people):
    with app.app_context():
        lesson = _scheduled_lesson(people)
        confirm_lesson(lesson.id, people["learner"])
        # Model a lost reservation: the individual user row is still valid, but the
        # cross-table reservation invariant has been broken outside this transaction.
        db.session.get(User, people["learner"]).reserved_points = 0
        db.session.commit()
        before = _snapshot(lesson.id)

        with pytest.raises(ValueError, match="reserved point could not be transferred"):
            confirm_lesson(lesson.id, people["teacher"])

        assert _snapshot(lesson.id) == before


@pytest.mark.parametrize("status", ["requested", "scheduled"])
def test_missing_reservation_rolls_back_cancellation(app, people, status):
    with app.app_context():
        lesson = _request(people) if status == "requested" else _scheduled_lesson(people)
        db.session.get(User, people["learner"]).reserved_points = 0
        db.session.commit()
        before = _snapshot(lesson.id)

        with pytest.raises(ValueError, match="reserved point could not be released"):
            cancel_lesson(lesson.id, people["learner"])

        assert _snapshot(lesson.id) == before


def test_skipped_teacher_credit_rolls_back_debit_and_completion(app, people):
    with app.app_context():
        lesson = _scheduled_lesson(people)
        confirm_lesson(lesson.id, people["learner"])
        db.session.execute(text("""
            CREATE TRIGGER skip_teacher_credit BEFORE UPDATE OF points ON users
            WHEN NEW.id = :teacher_id AND NEW.points > OLD.points
            BEGIN SELECT RAISE(IGNORE); END
        """.replace(":teacher_id", str(people["teacher"]))))
        db.session.commit()
        before = _snapshot(lesson.id)

        with pytest.raises(ValueError, match="reserved point could not be transferred"):
            confirm_lesson(lesson.id, people["teacher"])

        assert _snapshot(lesson.id) == before
    assert balances(app, people)["learner"] == (3, 1, 2)


def test_completed_lesson_cannot_be_cancelled(app, people):
    with app.app_context():
        lesson = _scheduled_lesson(people)
        confirm_lesson(lesson.id, people["learner"])
        confirm_lesson(lesson.id, people["teacher"])
        before = _snapshot(lesson.id)

        with pytest.raises(ValueError, match="already completed"):
            cancel_lesson(lesson.id, people["learner"])

        assert _snapshot(lesson.id) == before
    assert balances(app, people)["learner"] == (2, 0, 2)


def test_lesson_only_chats_skip_people_already_in_the_inbox(app, people):
    with app.app_context():
        _request(people)

        assert lesson_only_chats(people["learner"], {people["teacher"]}) == []


def test_lesson_only_chats_keep_the_newest_lesson_for_each_person(app, people):
    with app.app_context():
        older = _request(people)
        older.created_at = now() - timedelta(days=1)
        db.session.commit()
        newest = _request(people, scheduled_at=now() + timedelta(days=2))

        chats = lesson_only_chats(people["learner"], set())

        assert [(person.id, lesson.id) for person, lesson in chats] == [
            (people["teacher"], newest.id),
        ]


def test_teacher_first_confirmation_is_recorded_as_a_chat_event(app, people):
    with app.app_context():
        lesson = _scheduled_lesson(people)
        confirm_lesson(lesson.id, people["teacher"])

        confirmations = [
            (time, event_lesson.id)
            for time, step, event_lesson in lesson_events(people["learner"], people["teacher"])
            if step == "confirmed"
        ]

        assert confirmations == [(lesson.teacher_confirmed_at, lesson.id)]
