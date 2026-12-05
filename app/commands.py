"""Explicit database upgrades for existing installations."""
import click
from flask.cli import with_appcontext
from sqlalchemy import inspect

from app import db
from app.models import SecurityQuestion
from app.seed import seed_security_questions


@click.command("upgrade-db")
@with_appcontext
def upgrade_db_command():
    """Add missing profile, points and recovery columns while preserving saved balances."""
    added = []
    with db.engine.begin() as connection:
        SecurityQuestion.__table__.create(connection, checkfirst=True)
        columns = {column["name"] for column in inspect(connection).get_columns("users")}
        for name, definition in (
            ("date_of_birth", "DATE"),
            ("points", "INTEGER NOT NULL DEFAULT 3 CHECK (points >= 0)"),
            ("reserved_points", "INTEGER NOT NULL DEFAULT 0 "
             "CHECK (reserved_points >= 0 AND reserved_points <= points)"),
            ("security_question_id", "INTEGER REFERENCES security_question(id)"),
            ("security_answer_hash", "VARCHAR(255)"),
        ):
            if name not in columns:
                connection.exec_driver_sql(f"ALTER TABLE users ADD COLUMN {name} {definition}")
                added.append(name)
    seed_security_questions()
    for name in added:
        click.echo(f"Added users.{name}. Existing account data was preserved.")
    if not added:
        click.echo("Database is already up to date.")
