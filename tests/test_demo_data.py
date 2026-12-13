"""The demo data loaded by `flask --app app seed-demo` (app/demo_data.py), and run.py.

Skipping taken accounts, loading the catalog on start and the run.py tests come from
Marcel's #87.
"""
import importlib
import sys

import pytest

from app import db
from app.demo_data import LESSONS, PASSWORD, PEOPLE, seed_demo
from app.models import Lesson, Listing, Message, SecurityQuestion, Skill, User
from app.seed import SECURITY_QUESTIONS, seed_reference_data


@pytest.fixture
def demo(app, catalog):
    with app.app_context():
        assert seed_demo() is True


def test_every_demo_person_is_saved_with_their_skills(app, demo):
    with app.app_context():
        assert User.query.count() == len(PEOPLE)
        for name, (_, _, _, _, teaches, learns) in PEOPLE.items():
            user = User.query.filter_by(username=name).one()
            assert Listing.query.filter_by(user_id=user.id, type="teach").count() == len(teaches)
            assert Listing.query.filter_by(user_id=user.id, type="learn").count() == len(learns)
        assert Lesson.query.count() == len(LESSONS)
        assert Message.query.count() > 0


def test_points_add_up_for_everyone(app, demo):
    """Each person started with 3: completed lessons moved points; accepted lessons and
    requests the learner sent reserve one."""
    with app.app_context():
        for user in User.query.all():
            earned = Lesson.query.filter_by(teacher_id=user.id, status="completed").count()
            spent = Lesson.query.filter_by(learner_id=user.id, status="completed").count()
            reserved = (Lesson.query.filter_by(learner_id=user.id, status="scheduled").count()
                        + Lesson.query.filter_by(learner_id=user.id, status="requested",
                                                 requested_by_id=user.id).count())
            assert user.points == 3 + earned - spent, user.username
            assert user.reserved_points == reserved, user.username
        assert db.session.execute(db.select(User).filter_by(username="broke")).scalar_one().available_points == 0


def test_running_it_again_adds_nothing(app, demo):
    with app.app_context():
        assert seed_demo() is False
        assert User.query.count() == len(PEOPLE)


@pytest.mark.parametrize("name", ["demo", "broke", "alex", "maria fernanda gonzalez"])
def test_demo_accounts_can_sign_in(app, demo, name):
    client = app.test_client()
    response = client.post("/login", data={"username": name, "password": PASSWORD})
    assert response.headers["Location"] == "/dashboard"
    assert client.get("/dashboard").status_code == 200


def test_seed_demo_command_loads_catalog_and_people(app):
    result = app.test_cli_runner().invoke(args=["seed-demo"])
    assert "Added demo accounts" in result.output
    assert "already there" in app.test_cli_runner().invoke(args=["seed-demo"]).output


def test_lesson_times_are_whole_minutes(app, demo):
    # The request form only takes whole minutes, so demo times shouldn't have seconds.
    with app.app_context():
        assert all(lesson.scheduled_at.second == 0 for lesson in Lesson.query.all())


def test_login_page_tells_the_demo_password_only_with_demo_data(app, client, catalog):
    assert "demo1234" not in client.get("/login").get_data(as_text=True)
    with app.app_context():
        seed_demo()
    assert "demo1234" in client.get("/login").get_data(as_text=True)


def test_a_taken_username_or_email_is_skipped_and_left_untouched(app, catalog):
    """A real user called alex, and one with mateo's demo email, keep their accounts."""
    with app.app_context():
        question = SecurityQuestion.query.first()
        for username, email in (("alex", "alex@real.test"), ("someone", "mateo@demo.test")):
            user = User(username=username, email=email, security_question_id=question.id)
            user.set_password("real-password")
            user.set_security_answer("real")
            db.session.add(user)
        db.session.commit()

        assert seed_demo() is True

        alex = User.query.filter_by(username="alex").one()
        assert alex.email == "alex@real.test" and alex.check_password("real-password")
        assert User.query.filter_by(username="mateo").first() is None
        assert User.query.count() == len(PEOPLE)  # 15 demo people plus the 2 real accounts
        # No lesson or message points at the real accounts.
        real_ids = {alex.id, User.query.filter_by(username="someone").one().id}
        for lesson in Lesson.query.all():
            assert not {lesson.teacher_id, lesson.learner_id} & real_ids
        for message in Message.query.all():
            assert not {message.sender_id, message.receiver_id} & real_ids


def test_seed_reference_data_loads_catalog_and_questions_once(app):
    with app.app_context():
        seed_reference_data()
        skills = Skill.query.count()
        seed_reference_data()
        assert Skill.query.count() == skills > 0
        assert SecurityQuestion.query.count() == len(SECURITY_QUESTIONS)


# --- run.py -------------------------------------------------------------------

@pytest.fixture
def run_module(monkeypatch):
    """Import run.py against an in-memory database, with the real server start replaced."""
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    sys.modules.pop("run", None)
    module = importlib.import_module("run")
    started = []
    monkeypatch.setattr(module.app, "run", lambda **kwargs: started.append(kwargs))
    yield module, started
    with module.app.app_context():
        db.session.remove()
        db.drop_all()
    sys.modules.pop("run", None)


def test_importing_run_seeds_nothing(run_module):
    """flask --app run upgrade-db imports run.py, so the import itself must not touch data."""
    module, started = run_module
    with module.app.app_context():
        assert Skill.query.count() == 0
        assert SecurityQuestion.query.count() == 0
    assert started == []


def test_start_loads_the_catalog_and_questions_but_no_demo_people(run_module):
    """A fresh `python run.py` can be signed up to right away."""
    module, started = run_module
    module.start()
    with module.app.app_context():
        assert Skill.query.count() > 0
        assert SecurityQuestion.query.count() == len(SECURITY_QUESTIONS)
        assert User.query.count() == 0
    assert started == [{"host": "0.0.0.0", "port": 5001, "debug": True}]
