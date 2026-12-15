"""Importing run.py is safe for migrations; executing it seeds data and serves the app."""
import importlib
from pathlib import Path
import runpy
import sys

import pytest

from app import db
from app.models import SecurityQuestion, Skill, User
from app.seed import SECURITY_QUESTIONS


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


def test_executing_run_starts_with_reference_data(app, monkeypatch):
    started = []

    def serve(**kwargs):
        with app.app_context():
            assert Skill.query.count() > 0
            assert SecurityQuestion.query.count() == len(SECURITY_QUESTIONS)
            assert User.query.count() == 0
        started.append(kwargs)

    monkeypatch.setattr("app.create_app", lambda: app)
    monkeypatch.setattr(app, "run", serve)

    runpy.run_path(str(Path(__file__).resolve().parents[1] / "run.py"), run_name="__main__")

    assert started == [{"host": "0.0.0.0", "port": 5001, "debug": True}]
