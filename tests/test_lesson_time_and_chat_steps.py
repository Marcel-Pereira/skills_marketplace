"""Lesson times in each person's own timezone, and lesson steps shown in the chat."""
from datetime import timedelta

from app import db
from app.models import Lesson, User
from tests.lesson_helpers import (
    now, post_form, requested_lesson, scheduled_lesson, signed_in_client,
)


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
        lesson.scheduled_at = lesson.scheduled_at.replace(hour=13, minute=0)
        db.session.commit()
    teacher = signed_in_client(app, "points-teacher")
    assert "at 10:00 GMT-3" in authenticated_client.get("/lessons").get_data(as_text=True)
    assert "at 14:00 CET" in teacher.get("/lessons").get_data(as_text=True)


def test_form_without_a_timezone_says_it_uses_utc(authenticated_client, people):
    page = authenticated_client.get(f"/lessons/request/{people['teacher']}").get_data(as_text=True)
    assert "your time (UTC)" in page
    assert "Your timezone isn't set" in page


def test_chat_shows_request_accept_and_completion_for_both(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people, past=True)
    post_form(authenticated_client, f"/lessons/{lesson_id}/confirm")
    post_form(teacher, f"/lessons/{lesson_id}/confirm")

    learner_chat = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    teacher_chat = teacher.get("/chat/test-user").get_data(as_text=True)
    assert "asked for a Piano lesson" in learner_chat and "asked for a Piano lesson" in teacher_chat
    assert "accepted the Piano lesson" in learner_chat and "accepted the Piano lesson" in teacher_chat
    assert "You spent 1 point." in learner_chat
    assert "You earned 1 point." in teacher_chat
    assert f"#lesson-{lesson_id}" in learner_chat


def test_cancelled_request_says_so_in_the_chat(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    post_form(authenticated_client, f"/lessons/{lesson_id}/cancel")
    page = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    assert "Cancelled." in page
    assert "accepted the" not in page


def test_outsider_chat_shows_no_lesson_steps(app, authenticated_client, people):
    requested_lesson(app, authenticated_client, people)
    outsider = signed_in_client(app, "points-outsider")
    assert "lesson-event" not in outsider.get("/chat/test-user").get_data(as_text=True)


def test_cancelled_accepted_lesson_says_so_on_the_accepted_line(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people)
    post_form(authenticated_client, f"/lessons/{lesson_id}/cancel")
    page = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    accepted_line = page[page.index("accepted the Piano lesson"):]
    assert "Cancelled." in accepted_line[:accepted_line.index("View lesson")]


def test_first_confirmation_shows_in_both_chats(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people, past=True)
    post_form(authenticated_client, f"/lessons/{lesson_id}/confirm")
    learner_chat = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    teacher_chat = teacher.get("/chat/test-user").get_data(as_text=True)
    assert "You confirmed the Piano lesson happened." in learner_chat
    assert "Waiting for points-teacher." in learner_chat
    assert "test-user confirmed the Piano lesson happened." in teacher_chat
    assert "Waiting for you." in teacher_chat


def test_timezone_warning_stays_next_to_the_other_persons_time(app, authenticated_client, people):
    with app.app_context():
        db.session.get(User, people["teacher"]).timezone = "Europe/Madrid"
        db.session.commit()
    page = authenticated_client.get(f"/lessons/request/{people['teacher']}").get_data(as_text=True)
    assert "Your timezone isn't set" in page
    assert 'id="lesson-time-theirs"' in page  # the script writes the other person's time here


def test_lesson_only_chat_shows_in_messages_for_both(app, authenticated_client, people):
    requested_lesson(app, authenticated_client, people)  # a request, but no messages yet
    teacher = signed_in_client(app, "points-teacher")
    assert "points-teacher" in authenticated_client.get("/messages").get_data(as_text=True)
    inbox = teacher.get("/messages").get_data(as_text=True)
    assert "test-user" in inbox and "Piano lesson: requested" in inbox
    assert "No chats yet" not in inbox


def test_skill_starting_with_a_vowel_reads_an(app, authenticated_client, people):
    from app.models import Skill
    with app.app_context():
        db.session.get(Skill, people["skill"]).name = "Oboe"
        db.session.commit()
    requested_lesson(app, authenticated_client, people)
    assert "asked for an Oboe lesson" in authenticated_client.get("/chat/points-teacher").get_data(as_text=True)


def test_offset_only_zones_read_as_gmt():
    import datetime as dt
    from app.profile_forms import local_time

    class Person:
        timezone = "America/Argentina/Buenos_Aires"
    when = dt.datetime(2026, 12, 9, 12, 0)
    assert local_time(when, "%H:%M", Person()) == "09:00 GMT-3"
    Person.timezone = "Asia/Kolkata"
    assert local_time(when, "%H:%M", Person()) == "17:30 IST"
    Person.timezone = "Asia/Kathmandu"   # only "+0545" as a name
    assert local_time(when, "%H:%M", Person()) == "17:45 GMT+5:45"


def test_signup_and_login_save_the_browser_timezone_once(app, client):
    from app.models import User
    with app.app_context():
        user = User(username="tz-user", email="tz@example.com")
        user.set_password("testpass123")
        db.session.add(user)
        db.session.commit()
    form = {"username": "tz-user", "password": "testpass123", "browser_timezone": "Asia/Tokyo"}
    client.get("/login")
    post_form(client, "/login", form)
    with app.app_context():
        assert User.query.filter_by(username="tz-user").one().timezone == "Asia/Tokyo"
    # A saved timezone is never replaced, and unknown names are ignored.
    post_form(client, "/logout")
    post_form(client, "/login", dict(form, browser_timezone="Europe/Paris"))
    with app.app_context():
        assert User.query.filter_by(username="tz-user").one().timezone == "Asia/Tokyo"

