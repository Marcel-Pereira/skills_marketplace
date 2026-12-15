import sqlite3
from contextlib import closing
from datetime import date

import pytest
from sqlalchemy import inspect

from app import create_app, db
from app.models import SecurityQuestion, User
from app.seed import SECURITY_QUESTIONS


LEGACY_ACCOUNT = {
    "id": 1,
    "email": "legacy@example.com",
    "username": "legacy-user",
    "password_hash": "saved-password-hash",
    "bio": "Existing bio",
    "country_code": "AR",
    "timezone": "America/Argentina/Buenos_Aires",
}
RECOVERY_VALUES = {
    "date_of_birth": date(2000, 4, 12),
    "security_question_id": 42,
    "security_answer_hash": "saved-answer-hash",
}
RECOVERY_COLUMNS = {
    "date_of_birth": "DATE",
    "security_question_id": "INTEGER REFERENCES security_question(id)",
    "security_answer_hash": "VARCHAR(255)",
}


@pytest.fixture
def legacy_app(tmp_path):
    apps = []

    def create(existing_values=None):
        existing_values = existing_values or {}
        database_path = tmp_path / f"legacy-{len(apps)}.db"
        with closing(sqlite3.connect(database_path)) as connection:
            connection.execute("""CREATE TABLE users (
                id INTEGER PRIMARY KEY, email VARCHAR(255) NOT NULL UNIQUE,
                username VARCHAR(50) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL,
                bio TEXT, country_code VARCHAR(2), timezone VARCHAR(50),
                created_at DATETIME NOT NULL
            )""")
            connection.execute("""INSERT INTO users VALUES (
                :id, :email, :username, :password_hash, :bio, :country_code,
                :timezone, '2026-01-01 12:00:00'
            )""", LEGACY_ACCOUNT)
            for name, value in existing_values.items():
                connection.execute(f"ALTER TABLE users ADD COLUMN {name} {RECOVERY_COLUMNS[name]}")
                if isinstance(value, date):
                    value = value.isoformat()
                connection.execute(f"UPDATE users SET {name} = ?", (value,))
            if "security_question_id" in existing_values:
                connection.execute("""CREATE TABLE security_question (
                    id INTEGER PRIMARY KEY, question TEXT NOT NULL UNIQUE
                )""")
                connection.execute(
                    "INSERT INTO security_question VALUES (?, ?)",
                    (existing_values["security_question_id"], SECURITY_QUESTIONS[0]),
                )
            connection.commit()
        app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path}",
        })
        apps.append(app)
        return app

    yield create

    for app in apps:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


def test_startup_does_not_upgrade_legacy_schema_or_seed_questions(legacy_app):
    app = legacy_app()
    with app.app_context():
        columns = {column["name"] for column in inspect(db.engine).get_columns("users")}
        assert columns.isdisjoint({*RECOVERY_COLUMNS, "points", "reserved_points"})
        assert SecurityQuestion.query.count() == 0


def test_upgrade_db_adds_missing_columns_and_recovery_foreign_key(legacy_app):
    app = legacy_app()
    result = app.test_cli_runner().invoke(args=["upgrade-db"])
    assert result.exit_code == 0, result.output

    with app.app_context():
        columns = {column["name"]: column for column in inspect(db.engine).get_columns("users")}
        for name in (*RECOVERY_COLUMNS, "points", "reserved_points"):
            assert f"Added users.{name}" in result.output
            assert columns[name]["nullable"] == (name in RECOVERY_COLUMNS)
        assert any(
            key["constrained_columns"] == ["security_question_id"]
            and key["referred_table"] == "security_question"
            and key["referred_columns"] == ["id"]
            for key in inspect(db.engine).get_foreign_keys("users")
        )


@pytest.mark.parametrize("existing_values", [
    pytest.param({}, id="legacy"),
    pytest.param({"date_of_birth": RECOVERY_VALUES["date_of_birth"]}, id="partial"),
    pytest.param(RECOVERY_VALUES, id="populated-recovery"),
])
def test_upgrade_db_preserves_account_and_existing_question_ids(legacy_app, existing_values):
    app = legacy_app(existing_values)
    result = app.test_cli_runner().invoke(args=["upgrade-db"])
    assert result.exit_code == 0, result.output

    expected = LEGACY_ACCOUNT | dict.fromkeys(RECOVERY_COLUMNS) | existing_values
    with app.app_context():
        user = db.session.execute(db.select(User)).scalar_one()
        assert {name: getattr(user, name) for name in expected} == expected
        questions = {question.question: question.id for question in SecurityQuestion.query.all()}
        assert set(questions) == set(SECURITY_QUESTIONS)
        if "security_question_id" in existing_values:
            assert questions[SECURITY_QUESTIONS[0]] == existing_values["security_question_id"]


def test_upgrade_db_is_idempotent_after_legacy_migration(legacy_app):
    app = legacy_app(RECOVERY_VALUES)
    runner = app.test_cli_runner()
    result = runner.invoke(args=["upgrade-db"])
    assert result.exit_code == 0, result.output
    with app.app_context():
        account = db.session.execute(db.select(User.__table__)).mappings().one()
        questions = {question.question: question.id for question in SecurityQuestion.query.all()}

    result = runner.invoke(args=["upgrade-db"])
    assert result.exit_code == 0, result.output
    assert "already up to date" in result.output
    with app.app_context():
        assert db.session.execute(db.select(User.__table__)).mappings().one() == account
        assert {
            question.question: question.id for question in SecurityQuestion.query.all()
        } == questions


def test_upgrade_db_is_a_noop_for_fresh_schema(app, user_id):
    with app.app_context():
        user = db.session.get(User, user_id)
        user.date_of_birth = date(2000, 4, 12)
        user.security_question = SecurityQuestion.query.first()
        user.set_security_answer("My first pet")
        question_id = user.security_question.id
        answer_hash = user.security_answer_hash
        db.session.commit()

    result = app.test_cli_runner().invoke(args=["upgrade-db"])
    assert result.exit_code == 0, result.output
    assert "already up to date" in result.output

    with app.app_context():
        user = db.session.get(User, user_id)
        assert (user.date_of_birth, user.security_question_id, user.security_answer_hash) == (
            date(2000, 4, 12), question_id, answer_hash
        )
