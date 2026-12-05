import sqlite3
from contextlib import closing
from datetime import date

import pytest
from sqlalchemy import inspect

from app import create_app, db
from app.models import SecurityQuestion, User
from app.seed import SECURITY_QUESTIONS


@pytest.mark.parametrize("existing_columns", [
    (),
    ("date_of_birth",),
    ("date_of_birth", "security_question_id"),
    ("date_of_birth", "security_answer_hash"),
    ("date_of_birth", "security_question_id", "security_answer_hash"),
])
def test_upgrade_db_preserves_legacy_and_partially_upgraded_accounts(tmp_path, existing_columns):
    database_path = tmp_path / "legacy.db"
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                email VARCHAR(255) NOT NULL UNIQUE,
                username VARCHAR(50) NOT NULL UNIQUE,
                password_hash VARCHAR(255) NOT NULL,
                bio TEXT,
                country_code VARCHAR(2),
                timezone VARCHAR(50),
                created_at DATETIME NOT NULL
            )
        """)
        connection.execute(
            "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (1, "legacy@example.com", "legacy-user", "saved-password-hash",
             "Existing bio", "AR", "America/Argentina/Buenos_Aires", "2026-01-01 12:00:00"),
        )
        for name in existing_columns:
            column_type = {
                "date_of_birth": "DATE",
                "security_question_id": "INTEGER REFERENCES security_question(id)",
                "security_answer_hash": "VARCHAR(255)",
            }[name]
            connection.execute(f"ALTER TABLE users ADD COLUMN {name} {column_type}")
        if "date_of_birth" in existing_columns:
            connection.execute("UPDATE users SET date_of_birth = '2000-04-12'")
        if "security_question_id" in existing_columns:
            connection.execute("""
                CREATE TABLE security_question (
                    id INTEGER PRIMARY KEY,
                    question TEXT NOT NULL UNIQUE
                )
            """)
            connection.execute(
                "INSERT INTO security_question VALUES (?, ?)", (42, SECURITY_QUESTIONS[0])
            )
            connection.execute("UPDATE users SET security_question_id = 42")
        if "security_answer_hash" in existing_columns:
            connection.execute("UPDATE users SET security_answer_hash = 'saved-answer-hash'")
        connection.commit()

    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path}",
    })
    with app.app_context():
        columns = {
            column["name"] for column in inspect(db.engine).get_columns("users")
        }
        for name in ("date_of_birth", "security_question_id", "security_answer_hash"):
            assert (name in columns) == (name in existing_columns)
        question_ids = {
            question.question: question.id for question in SecurityQuestion.query.all()
        }
        assert question_ids == (
            {SECURITY_QUESTIONS[0]: 42} if "security_question_id" in existing_columns else {}
        )

    runner = app.test_cli_runner()
    upgrade = runner.invoke(args=["upgrade-db"])
    assert upgrade.exit_code == 0, upgrade.output
    for name in ("date_of_birth", "security_question_id", "security_answer_hash"):
        if name not in existing_columns:
            assert f"Added users.{name}" in upgrade.output
    with app.app_context():
        upgraded_question_ids = {
            question.question: question.id for question in SecurityQuestion.query.all()
        }
        assert set(upgraded_question_ids) == set(SECURITY_QUESTIONS)
        for question, question_id in question_ids.items():
            assert upgraded_question_ids[question] == question_id
    repeated_upgrade = runner.invoke(args=["upgrade-db"])
    assert repeated_upgrade.exit_code == 0, repeated_upgrade.output
    assert "already up to date" in repeated_upgrade.output

    with app.app_context():
        columns = {column["name"]: column for column in inspect(db.engine).get_columns("users")}
        for name in ("date_of_birth", "security_question_id", "security_answer_hash"):
            assert columns[name]["nullable"]
        foreign_keys = inspect(db.engine).get_foreign_keys("users")
        assert any(
            key["constrained_columns"] == ["security_question_id"]
            and key["referred_table"] == "security_question"
            and key["referred_columns"] == ["id"]
            for key in foreign_keys
        )
        user = db.session.execute(db.select(User)).scalar_one()
        assert user.id == 1
        assert user.email == "legacy@example.com"
        assert user.username == "legacy-user"
        assert user.password_hash == "saved-password-hash"
        assert user.bio == "Existing bio"
        assert user.country_code == "AR"
        assert user.timezone == "America/Argentina/Buenos_Aires"
        assert user.date_of_birth == (date(2000, 4, 12) if "date_of_birth" in existing_columns else None)
        assert user.security_question_id == (42 if "security_question_id" in existing_columns else None)
        assert user.security_answer_hash == (
            "saved-answer-hash" if "security_answer_hash" in existing_columns else None
        )
        assert {
            question.question: question.id for question in SecurityQuestion.query.all()
        } == upgraded_question_ids
        db.session.remove()
        db.engine.dispose()


def test_upgrade_db_is_a_noop_for_fresh_schema(app, user_id):
    with app.app_context():
        user = db.session.get(User, user_id)
        user.date_of_birth = date(2000, 4, 12)
        user.security_question = SecurityQuestion.query.first()
        user.set_security_answer("My first pet")
        question_id = user.security_question.id
        answer_hash = user.security_answer_hash
        db.session.commit()

    runner = app.test_cli_runner()
    for _ in range(2):
        result = runner.invoke(args=["upgrade-db"])
        assert result.exit_code == 0, result.output
        assert "already up to date" in result.output

    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.date_of_birth == date(2000, 4, 12)
        assert user.security_question_id == question_id
        assert user.security_answer_hash == answer_hash
