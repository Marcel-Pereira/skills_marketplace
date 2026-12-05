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
    """Add profile and recovery fields without replacing existing accounts."""
    additions = []
    with db.engine.begin() as connection:
        SecurityQuestion.__table__.create(connection, checkfirst=True)
        columns = {column["name"] for column in inspect(connection).get_columns("users")}
        for name, column_type in (
            ("date_of_birth", "DATE"),
            ("security_question_id", "INTEGER REFERENCES security_question(id)"),
            ("security_answer_hash", "VARCHAR(255)"),
        ):
            if name not in columns:
                connection.exec_driver_sql(f"ALTER TABLE users ADD COLUMN {name} {column_type}")
                additions.append(name)
    seed_security_questions()
    if additions:
        for name in additions:
            click.echo(f"Added users.{name}.")
        click.echo("Existing account data was preserved.")
    else:
        click.echo("Database is already up to date.")
