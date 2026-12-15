"""Shared app, database, and sign-in setup for the tests."""
import pytest

from app import create_app, db
from app.models import Listing, SecurityQuestion, User
from app.seed import seed_security_questions, seed_skills
from lesson_helpers import add_people


# Pytest runs a fixture when a test includes its name as an argument.
# Data setup still happens even if the test never uses that argument itself.
@pytest.fixture
def app():
    """Make a fresh app and database for each test, then clean them up."""
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-session-secret",
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
    })
    try:
        with app.app_context():
            seed_security_questions()
        yield app
    finally:
        with app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()


@pytest.fixture
def catalog(app):
    """Add the skill catalog so the pickers and matching tests have skills to use.

    Pytest runs this setup when a test includes catalog as an argument,
    even if the test never uses that argument itself.
    """
    with app.app_context():
        seed_skills()


@pytest.fixture
def saved_skills(app, user_id):
    """Give the test a helper to read the user's saved skill choices."""
    def read(listing_type):
        with app.app_context():
            listings = Listing.query.filter_by(
                user_id=user_id, type=listing_type, is_active=True
            ).all()
            return sorted(listing.skill.name for listing in listings)
    return read


@pytest.fixture
def client(app):
    """Give the test a browser-like client for the app."""
    return app.test_client()


@pytest.fixture
def user_data(app):
    """Provide signup and login details for the test user."""
    with app.app_context():
        question_id = db.session.execute(
            db.select(SecurityQuestion.id).order_by(SecurityQuestion.id)
        ).scalars().first()
        assert question_id is not None

    return {
        "email": "test@example.com",
        "username": "test-user",
        "password": "secret-password",
        "confirm_password": "secret-password",
        "security_question_id": str(question_id),
        "security_answer": "Buenos Aires",
    }


@pytest.fixture
def user_id(app, user_data):
    """Save a test user and return their database ID."""
    with app.app_context():
        user = User(email=user_data["email"], username=user_data["username"])
        user.set_password(user_data["password"])
        db.session.add(user)
        db.session.commit()
        return user.id


@pytest.fixture
def people(app, user_id):
    """Add a teacher and an outsider for lesson and chat tests, and return their IDs."""
    return add_people(app, user_id)


@pytest.fixture
def authenticated_client(client, user_id, user_data):
    """Sign in the test user and return their client."""
    response = client.post(
        "/login",
        data={"username": user_data["username"], "password": user_data["password"]},
    )
    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"
    return client
