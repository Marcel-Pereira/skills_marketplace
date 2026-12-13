"""Fixes for problems found while testing the app in a browser with demo data."""
from app import db
from app.models import Lesson, Listing
from tests.lesson_helpers import offer, post_form, requested_lesson, scheduled_lesson, signed_in_client


def test_signed_in_pages_are_not_cached(authenticated_client):
    # So Back after signing out can't show private pages again.
    assert authenticated_client.get("/dashboard").headers["Cache-Control"] == "no-store"


def test_public_pages_can_still_be_cached(client):
    assert "no-store" not in client.get("/login").headers.get("Cache-Control", "")


def test_unknown_page_shows_a_friendly_not_found_page(authenticated_client):
    response = authenticated_client.get("/chat/test-user")  # chatting with myself
    assert response.status_code == 404
    page = response.get_data(as_text=True)
    assert "Page not found" in page
    assert "Sign out" in page  # still has the signed-in menu


def test_my_profile_with_a_skill_i_dont_have_shows_nobody(app, authenticated_client, people):
    # The outsider wants to learn the Guitar lessons I share, so My Profile shows them...
    with app.app_context():
        db.session.add(Listing(user_id=people["outsider"], skill_id=people["learner_skill"], type="learn"))
        db.session.commit()
    page = authenticated_client.get("/dashboard?mode=sharer&filter=profile").get_data(as_text=True)
    assert "points-outsider" in page
    # ...but asking for a skill I don't share (only possible by typing the URL) shows no one.
    page = authenticated_client.get("/dashboard?mode=sharer&filter=profile&skill=Piano").get_data(as_text=True)
    assert "points-outsider" not in page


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


def test_opening_a_form_only_address_shows_the_friendly_page(authenticated_client):
    response = authenticated_client.get("/lessons/1/accept")
    assert response.status_code == 405
    assert "Page not found" in response.get_data(as_text=True)


def test_same_two_people_cannot_book_the_same_time_twice(app, authenticated_client, people):
    from tests.lesson_helpers import ask, in_hours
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


def test_both_ways_page_has_points_and_a_skill_filter(app, authenticated_client, people):
    # Make the teacher a two-way match: they teach Piano (I want it) and want my Guitar lessons.
    with app.app_context():
        db.session.add(Listing(user_id=people["learner"], skill_id=people["skill"], type="learn"))
        db.session.add(Listing(user_id=people["teacher"], skill_id=people["learner_skill"], type="learn"))
        db.session.commit()
    page = authenticated_client.get("/matches").get_data(as_text=True)
    assert "points available" in page
    assert "points-teacher" in page and "By Skill" in page  # everyone shows until a skill is picked
    page = authenticated_client.get("/matches?skill=Piano").get_data(as_text=True)
    assert "points-teacher" in page and "By Skill (1)" in page
    page = authenticated_client.get("/matches?skill=Piano&remove_skill=Piano").get_data(as_text=True)
    assert "By Skill (1)" not in page and "points-teacher" in page
    page = authenticated_client.get("/matches?skill=Piano&open=1").get_data(as_text=True)
    assert '<details class="filter" open>' in page  # stays open to pick another skill


def test_timezone_menu_lists_each_place_once():
    from app.profile_forms import TIMEZONE_NAMES, TIMEZONE_OPTIONS
    assert "America/Argentina/Buenos_Aires" in TIMEZONE_OPTIONS
    assert "America/Buenos_Aires" not in TIMEZONE_OPTIONS  # old alias, not offered
    assert "America/Buenos_Aires" in TIMEZONE_NAMES        # but still accepted if saved
    assert "UTC" in TIMEZONE_OPTIONS


def test_request_form_can_come_back_with_back_button(authenticated_client, people):
    # Back must show the same form (same booking key), so resending it after a withdraw
    # gets the "lesson was cancelled" message instead of making a second lesson.
    response = authenticated_client.get(f"/lessons/request/{people['teacher']}")
    assert response.status_code == 200
    assert "no-store" not in response.headers.get("Cache-Control", "")
