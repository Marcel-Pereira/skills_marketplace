import click
from flask import Flask
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "main.login"
login_manager.login_message_category = "info"


def create_app(test_config=None):
    """Build the app. Tests pass test_config to use a separate in-memory database."""
    app = Flask(__name__)
    app.config.from_pyfile("config.py")
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    login_manager.init_app(app)

    # Templates call {{ form_token() }} inside every form that changes data (see security.py).
    from app.security import get_form_token
    app.add_template_global(get_form_token, "form_token")
    from app.recovery import recovery
    app.register_blueprint(recovery)

    from app.routes import main
    app.register_blueprint(main)

    from app.lessons import lessons
    app.register_blueprint(lessons)

    from app.commands import upgrade_db_command
    app.cli.add_command(upgrade_db_command)

    from app import models
    from app.seed import seed_demo_users, seed_reference_data

    # Run with 'flask --app app seed' to load the fixed skill catalog.
    @app.cli.command("seed")
    @click.option("--demo", is_flag=True, help="Also create the fake demo users.")
    def seed_command(demo):
        """Load the fixed categories, skills, and security questions."""
        seed_reference_data()
        print("Seeded categories, skills, and security questions.")
        if demo:
            print(f"Demo users created: {seed_demo_users()} (see README for the logins).")

    with app.app_context():
        db.create_all()

    return app
