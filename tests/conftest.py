import pytest

from app import create_app, db
from app.models import Listing, SecurityQuestion, User
from app.seed import seed_security_questions, seed_skills
from lesson_helpers import add_people


@pytest.fixture
def app():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app.app_context():
        seed_security_questions()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def catalog(app):
    """Load the fixed categories and skills. The test database starts empty, and the skill
    pickers (and the check that drops unknown skills) need the catalog to be there."""
    with app.app_context():
        seed_skills()


@pytest.fixture
def saved_skills(app, user_id):
    """Read active skill choices saved for the signed-in test user."""
    def read(listing_type):
        with app.app_context():
            listings = Listing.query.filter_by(
                user_id=user_id, type=listing_type, is_active=True
            ).all()
            return sorted(listing.skill.name for listing in listings)
    return read


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def user_data(app):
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
    with app.app_context():
        user = User(email=user_data["email"], username=user_data["username"])
        user.set_password(user_data["password"])
        db.session.add(user)
        db.session.commit()
        return user.id


@pytest.fixture
def people(app, user_id):
    """The signed-in test user plus a teacher and an outsider (see lesson_helpers.add_people)."""
    return add_people(app, user_id)


@pytest.fixture
def authenticated_client(client, user_id, user_data):
    response = client.post(
        "/login",
        data={"username": user_data["username"], "password": user_data["password"]},
    )
    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"
    return client
