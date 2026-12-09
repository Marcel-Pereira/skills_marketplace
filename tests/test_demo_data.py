"""The demo data loaded by `flask --app app seed-demo` (app/demo_data.py)."""
import pytest

from app import db
from app.demo_data import LESSONS, PASSWORD, PEOPLE, seed_demo
from app.models import Lesson, Listing, Message, User


@pytest.fixture
def demo(app, catalog):
    with app.app_context():
        assert seed_demo() is True


def test_every_demo_person_is_saved_with_their_skills(app, demo):
    with app.app_context():
        assert User.query.count() == len(PEOPLE)
        for name, (_, _, _, _, teaches, learns) in PEOPLE.items():
            user = User.query.filter_by(username=name).one()
            assert Listing.query.filter_by(user_id=user.id, type="teach").count() == len(teaches)
            assert Listing.query.filter_by(user_id=user.id, type="learn").count() == len(learns)
        assert Lesson.query.count() == len(LESSONS)
        assert Message.query.count() > 0


def test_points_add_up_for_everyone(app, demo):
    """Each person started with 3: completed lessons moved points, accepted ones reserve one."""
    with app.app_context():
        for user in User.query.all():
            earned = Lesson.query.filter_by(teacher_id=user.id, status="completed").count()
            spent = Lesson.query.filter_by(learner_id=user.id, status="completed").count()
            reserved = Lesson.query.filter_by(learner_id=user.id, status="scheduled").count()
            assert user.points == 3 + earned - spent, user.username
            assert user.reserved_points == reserved, user.username
        assert db.session.execute(db.select(User).filter_by(username="broke")).scalar_one().available_points == 0


def test_running_it_again_adds_nothing(app, demo):
    with app.app_context():
        assert seed_demo() is False
        assert User.query.count() == len(PEOPLE)


@pytest.mark.parametrize("name", ["demo", "broke", "alex", "maria_fernanda_gonzalez"])
def test_demo_accounts_can_sign_in(app, demo, name):
    client = app.test_client()
    response = client.post("/login", data={"username": name, "password": PASSWORD})
    assert response.headers["Location"] == "/dashboard"
    assert client.get("/dashboard").status_code == 200


def test_seed_demo_command_loads_catalog_and_people(app):
    result = app.test_cli_runner().invoke(args=["seed-demo"])
    assert "Added demo accounts" in result.output
    assert "already there" in app.test_cli_runner().invoke(args=["seed-demo"]).output


def test_lesson_times_are_whole_minutes(app, demo):
    # The request form only takes whole minutes, so demo times shouldn't have seconds.
    with app.app_context():
        assert all(lesson.scheduled_at.second == 0 for lesson in Lesson.query.all())


def test_login_page_tells_the_demo_password_only_with_demo_data(app, client, catalog):
    assert "demo1234" not in client.get("/login").get_data(as_text=True)
    with app.app_context():
        seed_demo()
    assert "demo1234" in client.get("/login").get_data(as_text=True)
