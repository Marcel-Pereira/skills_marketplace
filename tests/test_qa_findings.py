"""Fixes for problems found while testing the app in a browser with demo data."""
from app import db
from app.models import Listing
from tests.lesson_helpers import post_form, requested_lesson, scheduled_lesson, signed_in_client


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


def test_declining_a_request_says_no_points_were_involved(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    teacher = signed_in_client(app, "points-teacher")
    page = post_form(teacher, f"/lessons/{lesson_id}/cancel", follow_redirects=True).get_data(as_text=True)
    assert "Request cancelled. No points were involved." in page


def test_cancelling_an_accepted_lesson_says_the_point_is_free_again(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    lesson_id = scheduled_lesson(app, authenticated_client, teacher, people)
    page = post_form(authenticated_client, f"/lessons/{lesson_id}/cancel", follow_redirects=True).get_data(as_text=True)
    assert "Lesson cancelled. The reserved point is available again." in page
