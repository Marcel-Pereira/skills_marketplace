"""Participants see the right lesson timeline in their private chat."""
from lesson_helpers import post_form, requested_lesson, scheduled_lesson, signed_in_client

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
