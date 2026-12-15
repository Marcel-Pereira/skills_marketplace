"""Lesson requests: either person proposes, the other accepts or declines, and the chat shows it.

Status path: requested -> scheduled (accepted, learner's point reserved) -> completed
(both confirmed) or cancelled. See app/lessons.py for the rules.
"""
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app import db
from app.models import Lesson, User
from lesson_helpers import (
    ask, balances, in_hours, make_past, now, offer, only_lesson_id, post_form,
    requested_lesson, scheduled_lesson, signed_in_client, status_of,
)

UNCHANGED = {"learner": (3, 0, 3), "teacher": (3, 0, 3), "outsider": (3, 0, 3)}


# --- Answering a request ---

def test_the_other_person_can_decline_a_request(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    teacher = signed_in_client(app, "points-teacher")
    assert post_form(teacher, f"/lessons/{lesson_id}/cancel").status_code == 302
    assert status_of(app, lesson_id) == "cancelled"
    assert balances(app, people) == UNCHANGED


def test_the_sender_can_withdraw_a_request(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    assert post_form(authenticated_client, f"/lessons/{lesson_id}/cancel").status_code == 302
    assert status_of(app, lesson_id) == "cancelled"
    assert balances(app, people) == UNCHANGED


@pytest.mark.parametrize("sender", ["learner", "teacher"])
def test_the_sender_cannot_accept_their_own_request(app, authenticated_client, people, sender):
    teacher = signed_in_client(app, "points-teacher")
    if sender == "learner":
        lesson_id, client = requested_lesson(app, authenticated_client, people), authenticated_client
    else:
        assert offer(teacher, people).status_code == 302
        lesson_id, client = only_lesson_id(app), teacher
    assert post_form(client, f"/lessons/{lesson_id}/accept").status_code == 302
    assert status_of(app, lesson_id) == "requested"
    # The learner's own request reserved their point when sent; a teacher's offer did not.
    learner = (3, 1, 2) if sender == "learner" else (3, 0, 3)
    assert balances(app, people) == {**UNCHANGED, "learner": learner}


def test_a_request_whose_time_has_passed_can_only_be_declined(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    make_past(app, lesson_id)
    teacher = signed_in_client(app, "points-teacher")
    assert post_form(teacher, f"/lessons/{lesson_id}/accept").status_code == 302
    assert status_of(app, lesson_id) == "requested"
    assert post_form(teacher, f"/lessons/{lesson_id}/cancel").status_code == 302
    assert status_of(app, lesson_id) == "cancelled"


def test_accepting_without_an_available_point_keeps_the_request_open(
    app, authenticated_client, people
):
    # A teacher's offer: the learner's point is only reserved when the learner accepts.
    teacher = signed_in_client(app, "points-teacher")
    assert offer(teacher, people).status_code == 302
    lesson_id = only_lesson_id(app)
    with app.app_context():
        db.session.get(User, people["learner"]).points = 0
        db.session.commit()
    assert post_form(authenticated_client, f"/lessons/{lesson_id}/accept").status_code == 302
    assert status_of(app, lesson_id) == "requested"
    assert balances(app, people)["learner"] == (0, 0, 0)


def test_a_cancelled_request_cannot_be_accepted(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    post_form(authenticated_client, f"/lessons/{lesson_id}/cancel")
    teacher = signed_in_client(app, "points-teacher")
    assert post_form(teacher, f"/lessons/{lesson_id}/accept").status_code == 302
    assert status_of(app, lesson_id) == "cancelled"
    assert balances(app, people) == UNCHANGED


def test_a_request_cannot_be_confirmed_before_it_is_accepted(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    make_past(app, lesson_id)
    teacher = signed_in_client(app, "points-teacher")
    for client in (authenticated_client, teacher):
        assert post_form(client, f"/lessons/{lesson_id}/confirm").status_code == 302
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        assert lesson.status == "requested"
        assert lesson.teacher_confirmed_at is None and lesson.learner_confirmed_at is None
    assert balances(app, people) == {**UNCHANGED, "learner": (3, 1, 2)}  # reserved when asked


# --- Who can be the learner or the teacher ---

def test_the_teacher_can_ask_to_learn_from_the_learner_and_then_pays(
    app, authenticated_client, people
):
    teacher = signed_in_client(app, "points-teacher")
    # points-teacher wants to learn Guitar from the signed-in user, who teaches it.
    response = post_form(teacher, f"/lessons/request/{people['learner']}", {
        "option": f"learn:{people['learner_skill']}", "scheduled_at": in_hours(24),
        "booking_key": str(uuid4()),
    })
    assert response.status_code == 302
    lesson_id = only_lesson_id(app)
    with app.app_context():
        lesson = db.session.get(Lesson, lesson_id)
        assert (lesson.learner_id, lesson.teacher_id) == (people["teacher"], people["learner"])
        assert lesson.requested_by_id == people["teacher"]

    assert post_form(authenticated_client, f"/lessons/{lesson_id}/accept").status_code == 302
    assert balances(app, people)["teacher"] == (3, 1, 2)   # the learner's point is reserved
    assert balances(app, people)["learner"] == (3, 0, 3)

    make_past(app, lesson_id)
    for client in (teacher, authenticated_client):
        assert post_form(client, f"/lessons/{lesson_id}/confirm").status_code == 302
    assert balances(app, people)["teacher"] == (2, 0, 2)
    assert balances(app, people)["learner"] == (4, 0, 4)


@pytest.mark.parametrize("option_for", ["learn_unknown_skill", "teach_unowned_skill"])
def test_a_request_needs_a_skill_that_the_right_person_teaches(
    app, authenticated_client, people, option_for
):
    # Piano is taught by the teacher. The learner does not teach Piano, so "teach Piano" is invalid,
    # and the learner does not teach Piano to the teacher either.
    option = {
        "learn_unknown_skill": f"learn:{people['learner_skill']}",  # the teacher does not teach Guitar
        "teach_unowned_skill": f"teach:{people['skill']}",          # the learner does not teach Piano
    }[option_for]
    assert ask(authenticated_client, people, option=option).status_code == 400
    assert balances(app, people) == UNCHANGED
    with app.app_context():
        assert db.session.query(Lesson).count() == 0


def test_a_request_to_yourself_is_not_found(authenticated_client, people):
    assert authenticated_client.get(f"/lessons/request/{people['learner']}").status_code == 404
    assert authenticated_client.get("/lessons/request/999999").status_code == 404


def test_the_request_page_offers_both_roles(authenticated_client, people):
    page = authenticated_client.get(f"/lessons/request/{people['teacher']}").get_data(as_text=True)
    assert 'label="Learn from points-teacher"' in page
    assert f'value="learn:{people["skill"]}"' in page            # Piano, taught by the teacher
    assert 'label="Teach points-teacher"' in page
    assert f'value="teach:{people["learner_skill"]}"' in page    # Guitar, taught by me
    assert 'name="form_token"' in page


def test_the_request_page_explains_a_missing_group(app, authenticated_client, people):
    with app.app_context():
        db.session.get(User, people["learner"]).points = 0
        db.session.commit()
    page = authenticated_client.get(f"/lessons/request/{people['teacher']}").get_data(as_text=True)
    assert 'label="Learn from' not in page
    assert "You need one available point" in page

    outsider = signed_in_client(app, "points-outsider")    # teaches nothing
    page = outsider.get(f"/lessons/request/{people['teacher']}").get_data(as_text=True)
    assert 'label="Teach' not in page
    assert "no teaching skills listed" in page


# --- The Lessons page ---

def test_the_lessons_page_lists_every_status_for_both_people(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    with app.app_context():
        db.session.get(User, people["learner"]).points = 4  # each request reserves a point
        db.session.commit()
    for days in (1, 2, 3, 4):
        assert ask(authenticated_client, people, scheduled_at=in_hours(24 * days)).status_code == 302
    with app.app_context():
        ids = [lesson.id for lesson in Lesson.query.order_by(Lesson.id)]
    requested, scheduled, completed, cancelled = ids
    post_form(teacher, f"/lessons/{scheduled}/accept")
    post_form(teacher, f"/lessons/{completed}/accept")
    make_past(app, completed)
    post_form(teacher, f"/lessons/{completed}/confirm")
    post_form(authenticated_client, f"/lessons/{completed}/confirm")
    post_form(teacher, f"/lessons/{cancelled}/cancel")
    assert [status_of(app, i) for i in ids] == ["requested", "scheduled", "completed", "cancelled"]

    for client in (authenticated_client, teacher):
        page = client.get("/lessons").get_data(as_text=True)
        for label in ("Requested", "Scheduled", "Completed", "Cancelled"):
            assert f'<span class="lesson-status">{label}</span>' in page
    outsider = signed_in_client(app, "points-outsider")
    assert 'class="lesson-status"' not in outsider.get("/lessons").get_data(as_text=True)


def test_the_lessons_page_gives_each_person_the_right_buttons(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    teacher = signed_in_client(app, "points-teacher")

    sender_page = authenticated_client.get("/lessons").get_data(as_text=True)
    assert "Withdraw request" in sender_page and "Waiting for points-teacher" in sender_page
    assert f"/lessons/{lesson_id}/accept" not in sender_page

    receiver_page = teacher.get("/lessons").get_data(as_text=True)
    assert f"/lessons/{lesson_id}/accept" in receiver_page and "Decline" in receiver_page
    assert "Withdraw request" not in receiver_page


# --- Pinned prompts in the chat ---

def test_the_chat_shows_a_request_to_the_person_who_must_answer(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    teacher = signed_in_client(app, "points-teacher")

    page = teacher.get("/chat/test-user").get_data(as_text=True)
    assert 'class="lesson-popups"' in page
    assert "test-user proposed a lesson" in page
    assert f"/lessons/{lesson_id}/accept" in page and f"/lessons/{lesson_id}/cancel" in page
    assert 'name="next" value="/chat/test-user"' in page
    assert 'name="form_token"' in page

    # The sender has nothing to answer, so no box is pinned for them.
    assert "lesson-popups" not in authenticated_client.get("/chat/points-teacher").get_data(as_text=True)


def test_a_chat_only_shows_prompts_from_that_conversation(app, authenticated_client, people):
    requested_lesson(app, authenticated_client, people)
    outsider = signed_in_client(app, "points-outsider")
    response = post_form(outsider, f"/lessons/request/{people['teacher']}", {
        "option": f"learn:{people['skill']}", "scheduled_at": in_hours(30),
        "booking_key": str(uuid4()),
    })
    assert response.status_code == 302
    teacher = signed_in_client(app, "points-teacher")

    with_learner = teacher.get("/chat/test-user").get_data(as_text=True)
    with_outsider = teacher.get("/chat/points-outsider").get_data(as_text=True)
    assert "test-user proposed" in with_learner and "points-outsider proposed" not in with_learner
    assert "points-outsider proposed" in with_outsider and "test-user proposed" not in with_outsider


def test_accepting_from_the_chat_returns_to_the_chat(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    teacher = signed_in_client(app, "points-teacher")
    response = post_form(teacher, f"/lessons/{lesson_id}/accept", {"next": "/chat/test-user"})
    assert response.status_code == 302 and response.headers["Location"] == "/chat/test-user"
    assert balances(app, people)["learner"] == (3, 1, 2)
    assert "lesson-popups" not in teacher.get("/chat/test-user").get_data(as_text=True)


@pytest.mark.parametrize("next_url", [
    "https://evil.example/", "//evil.example", "/\\evil.example", "javascript:alert(1)", "",
])
def test_next_cannot_send_people_to_another_site(app, authenticated_client, people, next_url):
    assert ask(authenticated_client, people).status_code == 302
    lesson_id = only_lesson_id(app)
    teacher = signed_in_client(app, "points-teacher")
    response = post_form(teacher, f"/lessons/{lesson_id}/cancel", {"next": next_url})
    assert response.status_code == 302 and response.headers["Location"] == "/lessons"


def test_a_request_that_can_no_longer_be_accepted_only_offers_decline(
    app, authenticated_client, people
):
    lesson_id = requested_lesson(app, authenticated_client, people)
    make_past(app, lesson_id)
    teacher = signed_in_client(app, "points-teacher")
    page = teacher.get("/chat/test-user").get_data(as_text=True)
    assert f"/lessons/{lesson_id}/accept" not in page
    assert f"/lessons/{lesson_id}/cancel" in page
    assert "can't be accepted" in page


def test_after_the_lesson_time_the_chat_asks_whether_it_happened(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people)
    # Before the lesson time there is nothing to ask.
    assert "Did your" not in authenticated_client.get("/chat/points-teacher").get_data(as_text=True)

    make_past(app, lesson_id)
    for client, other in ((authenticated_client, "points-teacher"), (teacher, "test-user")):
        page = client.get(f"/chat/{other}").get_data(as_text=True)
        assert f"Did your Piano lesson with {other} happen?" in page
        assert f"/lessons/{lesson_id}/confirm" in page

    # The learner answers from the chat. Their box goes away, the teacher's stays.
    response = post_form(authenticated_client, f"/lessons/{lesson_id}/confirm",
                         {"next": "/chat/points-teacher"})
    assert response.headers["Location"] == "/chat/points-teacher"
    assert "Did your" not in authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    assert "Did your" in teacher.get("/chat/test-user").get_data(as_text=True)
    assert balances(app, people)["learner"] == (3, 1, 2)   # one answer is not enough

    post_form(teacher, f"/lessons/{lesson_id}/confirm", {"next": "/chat/test-user"})
    assert "Did your" not in teacher.get("/chat/test-user").get_data(as_text=True)
    assert balances(app, people)["learner"] == (2, 0, 2)
    assert balances(app, people)["teacher"] == (4, 0, 4)


def test_once_the_other_person_confirmed_the_chat_no_longer_offers_to_cancel(
    app, authenticated_client, people
):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people, past=True)
    post_form(teacher, f"/lessons/{lesson_id}/confirm")

    page = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    assert "points-teacher already confirmed" in page
    assert "Yes, it happened" in page and "No, cancel it" not in page
    # Cancelling anyway (a forged form) is refused and the point stays reserved.
    assert post_form(authenticated_client, f"/lessons/{lesson_id}/cancel").status_code == 302
    assert balances(app, people)["learner"] == (3, 1, 2)
    assert status_of(app, lesson_id) == "scheduled"


def test_saying_no_before_anyone_confirmed_cancels_and_releases_the_point(
    app, authenticated_client, people
):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people, past=True)
    page = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    assert "No, cancel it" in page
    response = post_form(authenticated_client, f"/lessons/{lesson_id}/cancel",
                         {"next": "/chat/points-teacher"})
    assert response.headers["Location"] == "/chat/points-teacher"
    assert status_of(app, lesson_id) == "cancelled"
    assert balances(app, people) == UNCHANGED


# --- Rules the database enforces on its own ---

@pytest.mark.parametrize("extra", [
    {"status": "requested", "requested_by": "outsider"},                      # sender not in the lesson
    {"status": "scheduled", "requested_by": "learner"},                       # accepted but no accepted_at
    {"status": "requested", "requested_by": "learner", "teacher_confirmed_at": "now"},  # confirmed too early
    {"status": "paused", "requested_by": "learner"},                          # not a real status
])
def test_the_database_refuses_impossible_lessons(app, people, extra):
    values = {key: value for key, value in extra.items() if key != "requested_by"}
    if values.get("teacher_confirmed_at") == "now":
        values["teacher_confirmed_at"] = now()
    with app.app_context():
        db.session.add(Lesson(
            teacher_id=people["teacher"], learner_id=people["learner"], skill_id=people["skill"],
            requested_by_id=people[extra["requested_by"]], scheduled_at=now(),
            booking_key=str(uuid4()), **values,
        ))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_declining_a_learners_request_says_the_point_is_free_again(app, authenticated_client, people):
    # The learner's own request reserved their point when sent, so declining frees it.
    lesson_id = requested_lesson(app, authenticated_client, people)
    teacher = signed_in_client(app, "points-teacher")
    page = post_form(teacher, f"/lessons/{lesson_id}/cancel", follow_redirects=True).get_data(as_text=True)
    assert "Request cancelled. The reserved point is available again." in page


def test_declining_a_teachers_offer_says_no_points_were_involved(app, authenticated_client, people):
    # An offer reserves nothing until the learner accepts it.
    teacher = signed_in_client(app, "points-teacher")
    assert offer(teacher, people).status_code == 302
    with app.app_context():
        lesson_id = Lesson.query.one().id
    page = post_form(authenticated_client, f"/lessons/{lesson_id}/cancel",
                     follow_redirects=True).get_data(as_text=True)
    assert "Request cancelled. No points were involved." in page


def test_cancelling_an_accepted_lesson_says_the_point_is_free_again(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people)
    page = post_form(authenticated_client, f"/lessons/{lesson_id}/cancel", follow_redirects=True).get_data(as_text=True)
    assert "Lesson cancelled. The reserved point is available again." in page


def test_same_two_people_cannot_book_the_same_time_twice(app, authenticated_client, people):
    from lesson_helpers import ask, in_hours
    when = in_hours(30)
    assert ask(authenticated_client, people, scheduled_at=when).status_code == 302
    page = ask(authenticated_client, people, scheduled_at=when).get_data(as_text=True)
    assert "already have a lesson with this person at that time" in page
    with app.app_context():
        from app.models import Lesson
        assert Lesson.query.count() == 1


def test_refused_accept_redirects_back_with_the_error(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    # The learner sent it, so the learner can't accept it: the error shows after a redirect.
    response = post_form(authenticated_client, f"/lessons/{lesson_id}/accept", follow_redirects=True)
    assert response.request.path == "/lessons"
    assert "The other person has to answer it." in response.get_data(as_text=True)
