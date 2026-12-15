"""Exercise lesson points through requests, acceptance, confirmation, cancellation and upgrades.

A point is *reserved* when the learner commits: when they send a request to learn, or
when they accept a teacher's offer. It only *moves* from the learner to the teacher when
both people confirm after the lesson time.
Most checks go through the real pages (client.post), the race tests call the functions
in app/lessons.py directly from several threads.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
import sqlite3
from threading import Barrier, local
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import create_app, db
from app.lessons import (
    LEARN, TEACH, accept_lesson, cancel_lesson, confirm_lesson, existing_request, request_lesson,
)
from app.models import Lesson, Listing, User
from lesson_helpers import (
    PASSWORD, add_people, ask, balances, in_hours, make_past, now, offer, only_lesson_id,
    post_form, requested_lesson, scheduled_lesson, signed_in_client, status_of,
)


def test_signup_starts_with_three_points(client, app, user_data):
    assert client.post("/signup", data=user_data).status_code == 302
    with app.app_context():
        user = db.session.execute(db.select(User)).scalar_one()
        assert (user.points, user.reserved_points, user.available_points) == (3, 0, 3)


def test_initial_point_balance_is_visible(authenticated_client):
    response = authenticated_client.get("/lessons")
    assert response.status_code == 200
    assert "3 points" in response.get_data(as_text=True)


def test_asking_to_learn_reserves_a_point_right_away(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    assert balances(app, people) == {
        "learner": (3, 1, 2), "teacher": (3, 0, 3), "outsider": (3, 0, 3)
    }
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        assert lesson.status == "requested"
        assert (lesson.learner_id, lesson.teacher_id, lesson.skill_id) == (
            people["learner"], people["teacher"], people["skill"]
        )
        assert lesson.requested_by_id == people["learner"]
        assert lesson.accepted_at is None


@pytest.mark.parametrize("starting_points", [1, 3])
def test_accepting_a_learners_request_keeps_its_existing_reservation(
    app, authenticated_client, people, starting_points
):
    with app.app_context():
        db.session.get(User, people["learner"]).points = starting_points
        db.session.commit()
    lesson_id = requested_lesson(app, authenticated_client, people)
    teacher = signed_in_client(app, "points-teacher")

    assert post_form(teacher, f"/lessons/{lesson_id}/accept").status_code == 302

    assert balances(app, people) == {
        "learner": (starting_points, 1, starting_points - 1),
        "teacher": (3, 0, 3), "outsider": (3, 0, 3),
    }
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        assert lesson.status == "scheduled"
        assert lesson.accepted_at is not None
        assert lesson.teacher_confirmed_at is None
        assert lesson.learner_confirmed_at is None


def test_a_teachers_offer_does_not_reserve_the_learners_point(app, people):
    teacher = signed_in_client(app, "points-teacher")
    assert offer(teacher, people).status_code == 302
    assert balances(app, people)["learner"] == (3, 0, 3)


def test_accepting_a_teachers_offer_reserves_the_learners_point(
    app, authenticated_client, people
):
    teacher = signed_in_client(app, "points-teacher")
    assert offer(teacher, people).status_code == 302
    lesson_id = only_lesson_id(app)

    assert post_form(authenticated_client, f"/lessons/{lesson_id}/accept").status_code == 302

    assert balances(app, people)["learner"] == (3, 1, 2)
    assert status_of(app, lesson_id) == "scheduled"


def test_declining_a_teachers_offer_involves_no_points(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    assert offer(teacher, people).status_code == 302
    assert post_form(authenticated_client, f"/lessons/{only_lesson_id(app)}/cancel").status_code == 302
    assert balances(app, people)["learner"] == (3, 0, 3)




def test_repeated_accept_keeps_one_reservation(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people)
    assert post_form(teacher, f"/lessons/{lesson_id}/accept").status_code == 302
    assert balances(app, people)["learner"] == (3, 1, 2)


@pytest.mark.parametrize("role", ["learner", "teacher"])
def test_first_confirmation_keeps_the_point_reserved(
    app, authenticated_client, people, role
):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people, past=True)
    client = authenticated_client if role == "learner" else teacher

    assert post_form(client, f"/lessons/{lesson_id}/confirm").status_code == 302

    assert balances(app, people) == {
        "learner": (3, 1, 2), "teacher": (3, 0, 3), "outsider": (3, 0, 3)
    }
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        assert lesson.status == "scheduled"
        assert (lesson.learner_confirmed_at is not None) == (role == "learner")
        assert (lesson.teacher_confirmed_at is not None) == (role == "teacher")
        assert lesson.completed_at is None


@pytest.mark.parametrize("first", ["learner", "teacher"])
def test_second_confirmation_transfers_the_reserved_point(
    app, authenticated_client, people, first
):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people, past=True)
    clients = {"learner": authenticated_client, "teacher": teacher}
    second = "teacher" if first == "learner" else "learner"
    path = f"/lessons/{lesson_id}/confirm"
    assert post_form(clients[first], path).status_code == 302

    assert post_form(clients[second], path).status_code == 302

    assert balances(app, people) == {
        "learner": (2, 0, 2), "teacher": (4, 0, 4), "outsider": (3, 0, 3)
    }
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        assert lesson.status == "completed"
        assert lesson.completed_at is not None
        assert lesson.teacher_confirmed_at is not None
        assert lesson.learner_confirmed_at is not None


@pytest.mark.parametrize("role", ["learner", "teacher"])
def test_confirmation_retry_does_not_transfer_another_point(
    app, authenticated_client, people, role
):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people, past=True)
    path = f"/lessons/{lesson_id}/confirm"
    for client in (authenticated_client, teacher):
        assert post_form(client, path).status_code == 302
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        timestamps = (lesson.learner_confirmed_at, lesson.teacher_confirmed_at, lesson.completed_at)
    client = authenticated_client if role == "learner" else teacher

    assert post_form(client, path).status_code == 302

    assert balances(app, people) == {
        "learner": (2, 0, 2), "teacher": (4, 0, 4), "outsider": (3, 0, 3)
    }
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        assert lesson.status == "completed"
        assert (lesson.learner_confirmed_at, lesson.teacher_confirmed_at, lesson.completed_at) == timestamps


def test_the_learner_pays_even_when_the_teacher_sent_the_request(
    app, authenticated_client, people
):
    teacher_client = signed_in_client(app, "points-teacher")
    # The teacher proposes; the learner (the signed-in test user) accepts.
    assert offer(teacher_client, people).status_code == 302
    lesson_id = only_lesson_id(app)
    assert post_form(authenticated_client, f"/lessons/{lesson_id}/accept").status_code == 302
    make_past(app, lesson_id)
    for client in (teacher_client, authenticated_client):
        assert post_form(client, f"/lessons/{lesson_id}/confirm").status_code == 302
    assert balances(app, people) == {
        "learner": (2, 0, 2), "teacher": (4, 0, 4), "outsider": (3, 0, 3)
    }


def test_future_lesson_cannot_be_confirmed(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people)
    response = post_form(authenticated_client, f"/lessons/{lesson_id}/confirm")
    assert response.status_code == 302
    assert balances(app, people)["learner"] == (3, 1, 2)
    with app.app_context():
        assert db.session.get(Lesson, lesson_id).learner_confirmed_at is None


@pytest.mark.parametrize("role", ["learner", "teacher"])
def test_either_person_can_cancel_and_release_the_point(
    app, authenticated_client, people, role
):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people)
    client = authenticated_client if role == "learner" else teacher

    assert post_form(client, f"/lessons/{lesson_id}/cancel").status_code == 302

    assert balances(app, people) == {
        "learner": (3, 0, 3), "teacher": (3, 0, 3), "outsider": (3, 0, 3)
    }
    assert status_of(app, lesson_id) == "cancelled"


@pytest.mark.parametrize("role", ["learner", "teacher"])
def test_cancellation_retry_does_not_release_another_point(
    app, authenticated_client, people, role
):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people)
    client = authenticated_client if role == "learner" else teacher
    path = f"/lessons/{lesson_id}/cancel"
    assert post_form(client, path).status_code == 302

    assert post_form(client, path).status_code == 302

    assert balances(app, people) == {
        "learner": (3, 0, 3), "teacher": (3, 0, 3), "outsider": (3, 0, 3)
    }
    assert status_of(app, lesson_id) == "cancelled"


@pytest.mark.parametrize("role", ["learner", "teacher"])
def test_a_cancelled_lesson_cannot_be_confirmed(app, authenticated_client, people, role):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people, past=True)
    assert post_form(authenticated_client, f"/lessons/{lesson_id}/cancel").status_code == 302
    client = authenticated_client if role == "learner" else teacher

    assert post_form(client, f"/lessons/{lesson_id}/confirm").status_code == 302

    assert balances(app, people) == {
        "learner": (3, 0, 3), "teacher": (3, 0, 3), "outsider": (3, 0, 3)
    }
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        assert lesson.status == "cancelled"
        assert lesson.learner_confirmed_at is None
        assert lesson.teacher_confirmed_at is None


def test_pending_confirmation_keeps_reservation_and_prevents_cancellation(
    app, authenticated_client, people
):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people, past=True)
    assert post_form(teacher, f"/lessons/{lesson_id}/confirm").status_code == 302
    for client in (authenticated_client, teacher):
        assert post_form(client, f"/lessons/{lesson_id}/cancel").status_code == 302
    assert balances(app, people)["learner"] == (3, 1, 2)
    assert balances(app, people)["teacher"] == (3, 0, 3)
    assert status_of(app, lesson_id) == "scheduled"


@pytest.mark.parametrize("starting_points", [1, 3])
def test_asking_cannot_reserve_more_than_available_points(
    app, authenticated_client, people, starting_points
):
    with app.app_context():
        db.session.get(User, people["learner"]).points = starting_points
        db.session.commit()
    # Each request reserves a point, so the learner can't ask for more than they can pay.
    for day in range(starting_points):
        assert ask(authenticated_client, people, scheduled_at=in_hours(24 * (day + 1))
                   ).status_code == 302
    assert ask(authenticated_client, people, scheduled_at=in_hours(24 * 9)).status_code == 400
    assert balances(app, people)["learner"] == (starting_points, starting_points, 0)


def test_accepting_offers_cannot_reserve_more_than_available_points(
    app, authenticated_client, people
):
    teacher = signed_in_client(app, "points-teacher")
    with app.app_context():
        db.session.get(User, people["learner"]).points = 1
        db.session.commit()
    for day in (1, 2):
        assert offer(teacher, people, scheduled_at=in_hours(24 * day)).status_code == 302
    with app.app_context():
        first, second = [lesson.id for lesson in Lesson.query.order_by(Lesson.id)]
    assert post_form(authenticated_client, f"/lessons/{first}/accept").status_code == 302
    assert post_form(authenticated_client, f"/lessons/{second}/accept").status_code == 302
    assert balances(app, people)["learner"] == (1, 1, 0)
    assert status_of(app, second) == "requested"


def test_a_learner_without_an_available_point_cannot_ask_for_a_lesson(
    app, authenticated_client, people
):
    with app.app_context():
        db.session.get(User, people["learner"]).points = 0
        db.session.commit()
    assert ask(authenticated_client, people).status_code == 400
    with app.app_context():
        assert db.session.query(Lesson).count() == 0


def test_only_participants_see_and_change_their_lessons(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people, past=True)
    outsider = signed_in_client(app, "points-outsider")
    page = outsider.get("/lessons").get_data(as_text=True)
    assert "points-teacher" not in page
    assert "Piano" not in page
    for action in ("accept", "confirm", "cancel"):
        assert post_form(outsider, f"/lessons/{lesson_id}/{action}").status_code == 404
        assert post_form(outsider, f"/lessons/999999/{action}").status_code == 404
    assert balances(app, people)["learner"] == (3, 1, 2)


@pytest.mark.parametrize(
    "path",
    ["/lessons", "/lessons/request/1", "/lessons/1/accept", "/lessons/1/confirm", "/lessons/1/cancel"],
)
def test_lesson_pages_require_login(client, path):
    method = "POST" if path.endswith(("accept", "confirm", "cancel")) else "GET"
    assert client.open(path, method=method).status_code == 302


@pytest.mark.parametrize("action,token_source", [
    ("request", "missing"), ("request", "wrong"),
    ("accept", "wrong"), ("confirm", "wrong"), ("cancel", "wrong"),
])
def test_lesson_changes_require_the_session_form_token(
    app, authenticated_client, people, action, token_source
):
    lesson_id = None
    if action == "request":
        client = authenticated_client
        path = f"/lessons/request/{people['teacher']}"
        data = {"option": f"learn:{people['skill']}", "scheduled_at": in_hours(24),
                "booking_key": str(uuid4())}
    else:
        teacher = signed_in_client(app, "points-teacher")
        if action == "accept":
            lesson_id = requested_lesson(app, authenticated_client, people)
            client = teacher
        else:
            lesson_id = scheduled_lesson(
                app, authenticated_client, teacher, people, past=action == "confirm"
            )
            client = authenticated_client
        path = f"/lessons/{lesson_id}/{action}"
        data = {}
    with client.session_transaction() as session:
        session["form_token"] = "expected-session-token"
    if token_source == "wrong":
        data["form_token"] = "not-the-session-token"
    before = balances(app, people)
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id) if lesson_id else None
        original_state = (
            lesson.status, lesson.learner_confirmed_at, lesson.teacher_confirmed_at
        ) if lesson else None

    assert client.post(path, data=data).status_code == 400

    assert balances(app, people) == before
    with app.app_context():
        assert db.session.query(Lesson).count() == (1 if lesson_id else 0)
        if lesson_id:
            lesson = db.session.get(Lesson, lesson_id)
            assert (lesson.status, lesson.learner_confirmed_at, lesson.teacher_confirmed_at) == original_state


@pytest.mark.parametrize("field,value", [
    ("scheduled_at", "not-a-date"),
    ("scheduled_at", "2020-01-01T12:00"),
    ("option", "learn:999999"),
    ("option", "learn:Piano"),
    ("option", "bogus:1"),
    ("option", ""),
    ("booking_key", "not-a-uuid"),
])
def test_invalid_request_changes_neither_points_nor_lessons(
    app, authenticated_client, people, field, value
):
    assert ask(authenticated_client, people, **{field: value}).status_code == 400
    assert balances(app, people)["learner"] == (3, 0, 3)
    with app.app_context():
        assert db.session.query(Lesson).count() == 0


def test_only_an_active_teaching_skill_can_be_requested(app, authenticated_client, people):
    with app.app_context():
        listing = Listing.query.filter_by(user_id=people["teacher"]).one()
        listing.is_active = False
        db.session.commit()
    assert ask(authenticated_client, people).status_code == 400
    assert balances(app, people)["learner"] == (3, 0, 3)


def test_completion_rolls_back_both_accounts_if_crediting_teacher_fails(
    app, authenticated_client, people
):
    teacher_client = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher_client, people, past=True)
    with app.app_context():
        confirm_lesson(lesson_id, people["learner"])
        db.session.execute(text(f"""
            CREATE TRIGGER fail_teacher_credit BEFORE UPDATE OF points ON users
            WHEN NEW.id = {people['teacher']} AND NEW.points > OLD.points
            BEGIN SELECT RAISE(ABORT, 'test credit failure'); END
        """))
        db.session.commit()
        with pytest.raises(SQLAlchemyError):
            confirm_lesson(lesson_id, people["teacher"])
    assert balances(app, people)["learner"] == (3, 1, 2)
    assert balances(app, people)["teacher"] == (3, 0, 3)
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        assert lesson.status == "scheduled"
        assert lesson.teacher_confirmed_at is None
        db.session.execute(text("DROP TRIGGER fail_teacher_credit"))
        db.session.commit()
        confirm_lesson(lesson_id, people["teacher"])
    assert balances(app, people)["learner"] == (2, 0, 2)
    assert balances(app, people)["teacher"] == (4, 0, 4)


# --- Races between simultaneous requests (a real file database, one thread per request) ---

@pytest.fixture
def persistent_app(tmp_path):
    """Set up a temporary database file and users for tests with multiple threads."""
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'points.db'}"})
    with app.app_context():
        learner = User(username="points-learner", email="learner@example.test")
        learner.set_password(PASSWORD)
        db.session.add(learner)
        db.session.commit()
        learner_id = learner.id
    people = add_people(app, learner_id)
    yield app, people
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def new_request(app, people, hours):
    """Save a request from the learner to the teacher and return its id."""
    with app.app_context():
        return request_lesson(
            people["learner"], people["teacher"], LEARN, people["skill"],
            now() + timedelta(hours=hours), str(uuid4()),
        ).id


def new_offer(app, people, hours):
    """Save an offer from the teacher to teach the learner and return its id."""
    with app.app_context():
        return request_lesson(
            people["teacher"], people["learner"], TEACH, people["skill"],
            now() + timedelta(hours=hours), str(uuid4()),
        ).id


def test_concurrent_requests_cannot_reserve_the_last_point_twice(persistent_app):
    app, people = persistent_app
    with app.app_context():
        db.session.get(User, people["learner"]).points = 1
        db.session.commit()
    barrier = Barrier(2)

    def ask_at(hours):
        with app.app_context():
            barrier.wait(timeout=10)
            try:
                new_request(app, people, hours)
                return "sent"
            except ValueError:
                return "unavailable"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(ask_at, [24, 48]))
    assert sorted(results) == ["sent", "unavailable"]
    assert balances(app, people)["learner"] == (1, 1, 0)
    with app.app_context():
        assert db.session.query(Lesson).count() == 1


def test_concurrent_accepts_cannot_reserve_the_last_point_twice(persistent_app):
    app, people = persistent_app
    with app.app_context():
        db.session.get(User, people["learner"]).points = 1
        db.session.commit()
    first, second = new_offer(app, people, 24), new_offer(app, people, 48)
    barrier = Barrier(2)

    def accept(lesson_id):
        with app.app_context():
            barrier.wait(timeout=10)
            try:
                accept_lesson(lesson_id, people["learner"])
                return "accepted"
            except ValueError:
                return "unavailable"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(accept, [first, second]))
    assert sorted(results) == ["accepted", "unavailable"]
    assert balances(app, people)["learner"] == (1, 1, 0)
    with app.app_context():
        assert sorted(lesson.status for lesson in Lesson.query) == ["requested", "scheduled"]


def test_simultaneous_accepts_of_one_request_reserve_one_point(persistent_app):
    app, people = persistent_app
    lesson_id = new_request(app, people, 24)
    barrier = Barrier(2)

    def accept():
        with app.app_context():
            barrier.wait(timeout=10)
            accept_lesson(lesson_id, people["teacher"])

    with ThreadPoolExecutor(max_workers=2) as executor:
        for future in [executor.submit(accept) for _ in range(2)]:
            future.result()
    assert balances(app, people)["learner"] == (3, 1, 2)
    assert status_of(app, lesson_id) == "scheduled"


def test_simultaneous_accept_and_cancel_never_leave_a_point_reserved(persistent_app):
    app, people = persistent_app
    lesson_id = new_request(app, people, 24)
    barrier = Barrier(2)

    def act(function):
        with app.app_context():
            barrier.wait(timeout=10)
            try:
                function(lesson_id, people["teacher"])
            except ValueError:
                pass  # losing the race is allowed; leaving points reserved is not

    with ThreadPoolExecutor(max_workers=2) as executor:
        for future in [executor.submit(act, accept_lesson), executor.submit(act, cancel_lesson)]:
            future.result()
    assert status_of(app, lesson_id) == "cancelled"
    assert balances(app, people)["learner"] == (3, 0, 3)


def test_simultaneous_confirmations_transfer_one_point(persistent_app):
    app, people = persistent_app
    lesson_id = new_request(app, people, 24)
    with app.app_context():
        accept_lesson(lesson_id, people["teacher"])
    make_past(app, lesson_id)
    barrier = Barrier(2)

    def confirm(user_id):
        with app.app_context():
            barrier.wait(timeout=10)
            confirm_lesson(lesson_id, user_id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(confirm, [people["learner"], people["teacher"]]))
    assert balances(app, people)["learner"] == (2, 0, 2)
    assert balances(app, people)["teacher"] == (4, 0, 4)
    assert status_of(app, lesson_id) == "completed"


def test_simultaneous_retries_return_the_same_request(persistent_app, monkeypatch):
    app, people = persistent_app
    barrier = Barrier(2)
    lookups = local()
    booking_key = str(uuid4())
    scheduled_at = now() + timedelta(days=1)

    def simultaneous_lookup(*args):
        lesson = existing_request(*args)
        if not getattr(lookups, "started", False):
            lookups.started = True
            barrier.wait(timeout=10)
        return lesson

    monkeypatch.setattr("app.lessons.existing_request", simultaneous_lookup)

    def send():
        with app.app_context():
            return request_lesson(
                people["learner"], people["teacher"], LEARN, people["skill"],
                scheduled_at, booking_key,
            ).id

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(send) for _ in range(2)]
        lesson_ids = [future.result() for future in futures]
    assert lesson_ids[0] == lesson_ids[1]
    assert balances(app, people)["learner"] == (3, 1, 2)  # one request, one point
    with app.app_context():
        assert db.session.query(Lesson).count() == 1


def test_existing_accounts_receive_initial_points_and_upgrade_preserves_later_balances(tmp_path):
    database_path = tmp_path / "old_points.db"
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute("""CREATE TABLE users (
            id INTEGER PRIMARY KEY, email VARCHAR(255) NOT NULL UNIQUE,
            username VARCHAR(50) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL,
            bio TEXT, country_code VARCHAR(2), timezone VARCHAR(50), date_of_birth DATE,
            created_at DATETIME NOT NULL
        )""")
        connection.execute("INSERT INTO users VALUES (1, 'old@example.test', 'old-user', 'saved-hash', 'Saved bio', NULL, NULL, NULL, '2026-01-01 12:00:00')")
        connection.commit()
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path}"})
    runner = app.test_cli_runner()
    result = runner.invoke(args=["upgrade-db"])
    assert result.exit_code == 0, result.output
    with app.app_context():
        user = db.session.get(User, 1)
        assert (user.points, user.reserved_points, user.available_points) == (3, 0, 3)
        assert (user.bio, user.password_hash) == ("Saved bio", "saved-hash")
        user.points = 1
        db.session.commit()
    result = runner.invoke(args=["upgrade-db"])
    assert result.exit_code == 0, result.output
    with app.app_context():
        user = db.session.get(User, 1)
        assert (user.points, user.reserved_points) == (1, 0)
        db.session.remove()
        db.engine.dispose()
