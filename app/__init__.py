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

    # {{ some_utc_time | local('%d %b %H:%M') }} shows a stored time in the signed-in person's timezone
    from flask_login import current_user
    from app.profile_forms import local_time
    app.add_template_filter(lambda value, fmt: local_time(value, fmt, current_user), "local")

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
    from app.seed import seed_reference_data

    # Run with 'flask --app app seed' to load the fixed skill catalog.
    @app.cli.command("seed")
    def seed_command():
        """Load the fixed categories, skills, and security questions."""
        seed_reference_data()
        print("Seeded categories, skills, and security questions.")

    # Run with 'flask --app app seed-demo' to load the catalog plus demo people, chats and lessons.
    @app.cli.command("seed-demo")
    def seed_demo_command():
        """Load the catalog, then the demo accounts (see app/demo_data.py)."""
        from app.demo_data import seed_demo
        seed_reference_data()
        if seed_demo():
            print("Added demo accounts. Every password is demo1234 (see the README).")
        else:
            print("Demo accounts are already there.")

    # The login page tells testers the demo password, but only when the demo data is loaded
    def demo_loaded():
        from app.models import User
        return User.query.filter_by(email="demo@demo.test").first() is not None
    app.add_template_global(demo_loaded)

    with app.app_context():
        db.create_all()

    from flask import render_template, request
    from flask_login import current_user

    # Signed-in pages show private data (points, lessons, messages). Telling the browser not
    # to keep a copy means Back after signing out can't show them again.
    @app.after_request
    def no_cache_when_signed_in(response):
        # The request form is left out on purpose: Back must bring the same form (same
        # booking key) back, so resending it says the lesson was cancelled (no second lesson).
        if current_user.is_authenticated and request.endpoint not in ("static", "lessons.new_request"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # A plain page in the site's style instead of Flask's bare "Not Found", also used when
    # someone opens an address that only accepts forms (like /lessons/5/accept).
    @app.errorhandler(404)
    @app.errorhandler(405)
    def not_found(error):
        return render_template("not_found.html"), error.code

    return app
