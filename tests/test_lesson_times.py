"""Lesson time input and display use each participant's saved timezone."""
from datetime import datetime, timedelta

from app import db
from app.models import Lesson, User
from lesson_helpers import now, post_form, requested_lesson, signed_in_client

def set_timezone(app, user_id, zone):
    with app.app_context():
        db.session.get(User, user_id).timezone = zone
        db.session.commit()


def test_typed_time_is_read_in_my_timezone(app, authenticated_client, people):
    # The learner is in Buenos Aires (UTC-3), so 10:00 typed there is 13:00 UTC.
    set_timezone(app, people["learner"], "America/Argentina/Buenos_Aires")
    day = (now() + timedelta(days=3)).strftime("%Y-%m-%d")
    response = post_form(authenticated_client, f"/lessons/request/{people['teacher']}", {
        "option": f"learn:{people['skill']}", "scheduled_at": f"{day}T10:00",
        "booking_key": "12345678-1234-1234-1234-123456789012",
    })
    assert response.status_code == 302
    with app.app_context():
        assert db.session.execute(db.select(Lesson)).scalar_one().scheduled_at.strftime("%H:%M") == "13:00"


def test_each_person_sees_the_lesson_in_their_own_time(app, authenticated_client, people):
    set_timezone(app, people["learner"], "America/Argentina/Buenos_Aires")
    set_timezone(app, people["teacher"], "Europe/Madrid")
    lesson_id = requested_lesson(app, authenticated_client, people)
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        lesson.scheduled_at = datetime(2027, 1, 15, 13, 0)
        db.session.commit()
    teacher = signed_in_client(app, "points-teacher")
    assert "at 10:00 GMT-3" in authenticated_client.get("/lessons").get_data(as_text=True)
    assert "at 14:00 CET" in teacher.get("/lessons").get_data(as_text=True)


def test_form_without_a_timezone_says_it_uses_utc(authenticated_client, people):
    page = authenticated_client.get(f"/lessons/request/{people['teacher']}").get_data(as_text=True)
    assert "your time (UTC)" in page
    assert "Your timezone isn't set" in page
