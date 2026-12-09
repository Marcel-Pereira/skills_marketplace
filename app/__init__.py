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
    from app.seed import seed_security_questions, seed_skills

    # Run with 'flask --app app seed' to load the fixed skill catalog.
    @app.cli.command("seed")
    def seed_command():
        """Load the fixed categories, skills, and security questions."""
        seed_skills()
        seed_security_questions()
        print("Seeded categories, skills, and security questions.")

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
