"""Tests for the demo users and the start-up scripts (run.py, demo_run.py)."""
import importlib
import runpy
import sys
from pathlib import Path

import pytest

from app import db
from app.models import Category, Listing, SecurityQuestion, Skill, User
from app.routes import MIN_SKILLS
from app.seed import (
    CATALOG, DEMO_PASSWORD, DEMO_SECURITY_ANSWER, DEMO_USERS, SECURITY_QUESTIONS,
    seed_demo_users, seed_reference_data,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def listed_skills(username, listing_type):
    """Names of the skills a user teaches or learns (call inside an app context)."""
    user = User.query.filter_by(username=username).one()
    listings = Listing.query.filter_by(user_id=user.id, type=listing_type).all()
    return {listing.skill.name for listing in listings}


# --- The demo data itself ---------------------------------------------------

def test_demo_skills_exist_exactly_once_in_the_catalog():
    """seed_demo_users() looks skills up by name, so a typo or a duplicate name would break it."""
    names = [name for skills in CATALOG.values() for name in skills]
    for data in DEMO_USERS:
        for name in data["teaches"] + data["learns"]:
            assert names.count(name) == 1, name


def test_every_demo_user_has_the_minimum_skills_for_teaching_and_learning():
    for data in DEMO_USERS:
        assert len(set(data["teaches"])) >= MIN_SKILLS, data["username"]
        assert len(set(data["learns"])) >= MIN_SKILLS, data["username"]


def test_demo_usernames_and_emails_are_unique():
    assert len({d["username"] for d in DEMO_USERS}) == len(DEMO_USERS)
    assert len({d["email"] for d in DEMO_USERS}) == len(DEMO_USERS)


# --- seed_reference_data() --------------------------------------------------

def test_seed_reference_data_loads_catalog_and_questions_once(app):
    with app.app_context():
        seed_reference_data()
        seed_reference_data()

        assert Category.query.count() == len(CATALOG)
        assert Skill.query.count() == sum(len(names) for names in CATALOG.values())
        assert SecurityQuestion.query.count() == len(SECURITY_QUESTIONS)


# --- seed_demo_users() ------------------------------------------------------

def test_demo_seed_works_on_a_database_with_no_catalog(app):
    """It loads the reference data itself, so it does not matter what ran before."""
    with app.app_context():
        assert Skill.query.count() == 0

        assert seed_demo_users() == len(DEMO_USERS)
        assert Skill.query.count() > 0


def test_demo_seed_saves_each_users_skills(app):
    with app.app_context():
        seed_demo_users()

        for data in DEMO_USERS:
            assert listed_skills(data["username"], "teach") == set(data["teaches"])
            assert listed_skills(data["username"], "learn") == set(data["learns"])


def test_demo_seed_is_idempotent(app):
    with app.app_context():
        assert seed_demo_users() == len(DEMO_USERS)
        users, listings = User.query.count(), Listing.query.count()

        assert seed_demo_users() == 0

        assert User.query.count() == users
        assert Listing.query.count() == listings


def test_demo_seed_keeps_existing_accounts_untouched(app):
    """A real user who took a demo username must not be overwritten or logged in as demo."""
    with app.app_context():
        seed_reference_data()
        existing = User(email="real@example.org", username="ana", bio="the real Ana")
        existing.set_password("not-the-demo-password")
        db.session.add(existing)
        db.session.commit()

        assert seed_demo_users() == len(DEMO_USERS) - 1

        ana = User.query.filter_by(username="ana").one()
        assert ana.email == "real@example.org"
        assert ana.bio == "the real Ana"
        assert not ana.check_password(DEMO_PASSWORD)
        assert Listing.query.filter_by(user_id=ana.id).count() == 0


def test_demo_passwords_and_security_answers_are_hashed_and_work(app):
    with app.app_context():
        seed_demo_users()

        for data in DEMO_USERS:
            user = User.query.filter_by(username=data["username"]).one()
            assert user.password_hash != DEMO_PASSWORD
            assert user.check_password(DEMO_PASSWORD)
            assert not user.check_password("wrong-password")
            assert user.security_question.question == SECURITY_QUESTIONS[0]
            assert user.check_security_answer(DEMO_SECURITY_ANSWER)


def test_demo_data_has_mutual_matches_and_one_user_without_any(app):
    """The demo only shows matching if some people fit each other and some do not."""
    with app.app_context():
        seed_demo_users()

        def mutual(first, second):
            return bool(
                listed_skills(first, "teach") & listed_skills(second, "learn")
                and listed_skills(second, "teach") & listed_skills(first, "learn")
            )

        assert mutual("ana", "ben")
        assert mutual("carla", "dev")
        assert not any(mutual("gina", d["username"]) for d in DEMO_USERS if d["username"] != "gina")


def test_demo_users_can_sign_in_and_see_their_matches(app, client):
    """Log in through the real form, then open the dashboard (Ana and Ben fit each other)."""
    with app.app_context():
        seed_demo_users()

    response = client.post("/login", data={"username": "ana", "password": DEMO_PASSWORD})
    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"

    page = client.get("/dashboard")
    assert page.status_code == 200
    assert "/chat/ben" in page.get_data(as_text=True)


# --- seed command -----------------------------------------------------------

def test_seed_command_does_not_create_demo_users_by_default(app):
    result = app.test_cli_runner().invoke(args=["seed"])

    assert result.exit_code == 0
    with app.app_context():
        assert User.query.count() == 0


def test_seed_command_demo_option_creates_demo_users(app):
    result = app.test_cli_runner().invoke(args=["seed", "--demo"])

    assert result.exit_code == 0
    assert f"Demo users created: {len(DEMO_USERS)}" in result.output
    with app.app_context():
        assert User.query.count() == len(DEMO_USERS)


# --- run.py and demo_run.py -------------------------------------------------

@pytest.fixture
def run_module(monkeypatch):
    """Import run.py against an in-memory database, with the real server start replaced."""
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    for name in ("run", "demo_run"):
        sys.modules.pop(name, None)
    module = importlib.import_module("run")
    started = []
    monkeypatch.setattr(module.app, "run", lambda **kwargs: started.append(kwargs))
    yield module, started
    with module.app.app_context():
        db.session.remove()
        db.drop_all()
    for name in ("run", "demo_run"):
        sys.modules.pop(name, None)


def test_importing_run_seeds_nothing(run_module):
    """flask --app run upgrade-db imports run.py, so the import itself must not touch data."""
    module, started = run_module
    with module.app.app_context():
        assert Skill.query.count() == 0
        assert SecurityQuestion.query.count() == 0
    assert started == []


def test_start_loads_reference_data_but_no_demo_users(run_module):
    module, started = run_module

    module.start()

    with module.app.app_context():
        assert Skill.query.count() > 0
        assert SecurityQuestion.query.count() == len(SECURITY_QUESTIONS)
        assert User.query.count() == 0
    assert started == [{"host": "0.0.0.0", "port": 5001, "debug": True}]


def test_start_twice_keeps_existing_data(run_module):
    """Restarting the app must not delete or duplicate anything."""
    module, _ = run_module
    module.start(demo=True)
    with module.app.app_context():
        counts = (Skill.query.count(), User.query.count(), Listing.query.count())

    module.start(demo=True)

    with module.app.app_context():
        assert (Skill.query.count(), User.query.count(), Listing.query.count()) == counts


def test_demo_run_script_starts_the_app_with_demo_users(run_module):
    module, started = run_module

    runpy.run_path(str(PROJECT_ROOT / "demo_run.py"), run_name="__main__")

    with module.app.app_context():
        assert User.query.count() == len(DEMO_USERS)
    assert len(started) == 1
