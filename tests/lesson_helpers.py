"""Helpers shared by the lesson, points and chat tests (plain functions, not fixtures).

Usually one test user (the signed-in "learner", username test-user) talks to a teacher
and, in some tests, to an outsider who is not part of the lesson.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app import db
from app.models import Category, Lesson, Listing, Skill, User

PASSWORD = "secret-password"
TEST_TOKEN = "test-form-token"


def now():
    """The current time as the database stores it: UTC, without timezone, no microseconds."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def in_hours(hours):
    """A lesson time, formatted like the datetime-local field of the request form."""
    return (now() + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M")


def add_people(app, learner_id):
    """Create a teacher (teaches Piano), an outsider, and a Guitar skill the learner teaches.

    Returns the ids in a dict: learner, teacher, outsider, skill (Piano), learner_skill (Guitar).
    """
    with app.app_context():
        teacher = User(username="points-teacher", email="teacher@example.test")
        outsider = User(username="points-outsider", email="outsider@example.test")
        for user in (teacher, outsider):
            user.set_password(PASSWORD)
        category = Category(name="Points test skills")
        piano = Skill(name="Piano", category=category)
        guitar = Skill(name="Guitar lessons", category=category)
        db.session.add_all([teacher, outsider, piano, guitar])
        db.session.flush()
        db.session.add(Listing(user_id=teacher.id, skill_id=piano.id, type="teach"))
        db.session.add(Listing(user_id=learner_id, skill_id=guitar.id, type="teach"))
        db.session.commit()
        return {"learner": learner_id, "teacher": teacher.id, "outsider": outsider.id,
                "skill": piano.id, "learner_skill": guitar.id}


def signed_in_client(app, username):
    """A new browser signed in as this user."""
    client = app.test_client()
    response = client.post("/login", data={"username": username, "password": PASSWORD})
    assert response.status_code == 302
    return client


def post_form(client, path, data=None, **extra):
    """POST a form the way a browser would, including this session's form token.

    The token is put in the session directly, so the test does not depend on which page
    was opened first. Tests of the token itself use client.post(...) without this helper.
    """
    with client.session_transaction() as session:
        token = session.setdefault("form_token", TEST_TOKEN)
    return client.post(path, data={**(data or {}), "form_token": token}, **extra)


def balances(app, people):
    """Return {role: (points, reserved, available)} and check the reservation rule.

    The rule: a person's reserved points always equal the lessons that hold one of their
    points as the learner: accepted, unfinished lessons, plus open requests they sent
    themselves. Checking it here covers every test that looks at balances, whatever flow
    it went through.
    """
    with app.app_context():
        for user in User.query.all():
            holding = Lesson.query.filter_by(learner_id=user.id, status="scheduled").count()
            holding += Lesson.query.filter_by(
                learner_id=user.id, requested_by_id=user.id, status="requested"
            ).count()
            assert user.reserved_points == holding, f"{user.username}: reserved != lessons holding a point"
        return {
            role: (user.points, user.reserved_points, user.available_points)
            for role in ("learner", "teacher", "outsider")
            for user in [db.session.get(User, people[role])]
        }


def ask(client, people, **overrides):
    """The learner asks the teacher for a Piano lesson tomorrow (sends the request form)."""
    values = {"option": f"learn:{people['skill']}", "scheduled_at": in_hours(24),
              "booking_key": str(uuid4())}
    values.update(overrides)
    return post_form(client, f"/lessons/request/{people['teacher']}", values)


def offer(client, people, **overrides):
    """The teacher offers the learner a Piano lesson tomorrow (sends the request form)."""
    values = {"option": f"teach:{people['skill']}", "scheduled_at": in_hours(24),
              "booking_key": str(uuid4())}
    values.update(overrides)
    return post_form(client, f"/lessons/request/{people['learner']}", values)


def only_lesson_id(app):
    """The id of the one lesson that exists in the database."""
    with app.app_context():
        return db.session.execute(db.select(Lesson)).scalar_one().id


def requested_lesson(app, learner_client, people):
    """The learner asks for a lesson; return its id (status requested)."""
    assert ask(learner_client, people).status_code == 302
    return only_lesson_id(app)


def scheduled_lesson(app, learner_client, teacher_client, people, *, past=False):
    """The learner asks, the teacher accepts; return the id (status scheduled, point reserved).

    With past=True the lesson time is moved to one hour ago, so it can be confirmed.
    """
    lesson_id = requested_lesson(app, learner_client, people)
    assert post_form(teacher_client, f"/lessons/{lesson_id}/accept").status_code == 302
    if past:
        make_past(app, lesson_id)
    return lesson_id


def make_past(app, lesson_id):
    """Move a lesson's time to one hour ago, as if the lesson had already taken place."""
    with app.app_context():
        db.session.get(Lesson, lesson_id).scheduled_at = now() - timedelta(hours=1)
        db.session.commit()


def status_of(app, lesson_id):
    """The current status of a lesson, read straight from the database."""
    with app.app_context():
        return db.session.get(Lesson, lesson_id).status
