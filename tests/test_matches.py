"""Tests for the Both ways dashboard mode."""

import re

import pytest

from app import db
from app.models import User, Skill, Listing


def add_person(username):
    """Create another user in the test database."""
    user = User(
        username=username,
        email=f"{username}@example.com",
        password_hash="unused",
    )
    db.session.add(user)
    db.session.flush()
    return user.id


def add_listing(user_id, name, listing_type, active=True):
    """Give a user an existing catalog skill."""
    skill = Skill.query.filter_by(name=name).first()
    assert skill is not None, f"Missing catalog skill: {name}"

    db.session.add(Listing(
        user_id=user_id,
        skill_id=skill.id,
        type=listing_type,
        is_active=active
    ))


@pytest.fixture
def matching_people(app, catalog, user_id):
    """Add people with two-way, one-way, and inactive matches to the test database.

    Pytest runs this setup when a test includes matching_people as an argument,
    even if the test never uses that argument itself.
    """
    with app.app_context():
        # Skills belonging to the signed-in user.
        add_listing(user_id, "Python", "learn")
        add_listing(user_id, "Spanish", "learn")
        add_listing(user_id, "Arabic", "teach")
        # The user could match themself if self-exclusion were missing.
        add_listing(user_id, "Python", "teach")

        # A genuine two-way match with multiple skills.
        mutual = add_person("mutual-match")
        add_listing(mutual, "Python", "teach")
        add_listing(mutual, "Spanish", "teach")
        add_listing(mutual, "Arabic", "learn")
        add_listing(mutual, "French", "teach")

        # Someone who can teach me, but cannot learn from me.
        teacher = add_person("teacher-only")
        add_listing(teacher, "Python", "teach")

        # Someone who can learn from me, but cannot teach me.
        learner = add_person("learner-only")
        add_listing(learner, "Arabic", "learn")

        # One direction is inactive, so this is not a match.
        inactive = add_person("inactive-match")
        add_listing(inactive, "Python", "teach")
        add_listing(inactive, "Arabic", "learn", active=False)

        # No matching skills in either direction.
        unrelated = add_person("unrelated-person")
        add_listing(unrelated, "French", "teach")

        db.session.commit()


def test_matches_requires_login(client):
    """The Both ways dashboard mode requires sign-in."""
    response = client.get("/dashboard?mode=both")

    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def card_names(response):
    assert response.status_code == 200
    return re.findall(r"<h3>(.*?)</h3>", response.get_data(as_text=True))


def test_matches_includes_only_other_people_with_active_two_way_skills_once(
    authenticated_client, matching_people
):
    response = authenticated_client.get("/dashboard?mode=both")

    assert card_names(response) == ["mutual-match"]


def test_matches_shows_both_skill_lists(
    authenticated_client, matching_people
):
    response = authenticated_client.get("/dashboard?mode=both")

    paragraphs = re.findall(
        r"<p>(Can teach:|Wants to learn:)(.*?)</p>",
        response.get_data(as_text=True), re.DOTALL,
    )
    assert [
        (label, re.findall(r"<span[^>]*>(.*?)</span>", content))
        for label, content in paragraphs
    ] == [
        ("Can teach:", ["Python", "Spanish"]),
        ("Wants to learn:", ["Arabic"]),
    ]


@pytest.mark.parametrize("missing_direction", ["learn", "teach"])
def test_matches_requires_both_profile_skill_directions(
    authenticated_client, app, matching_people, user_id, missing_direction
):
    with app.app_context():
        Listing.query.filter_by(
            user_id=user_id, type=missing_direction,
        ).delete()
        db.session.commit()

    response = authenticated_client.get("/dashboard?mode=both")

    assert card_names(response) == []


def test_matches_empty_state(authenticated_client):
    response = authenticated_client.get("/dashboard?mode=both")

    assert response.status_code == 200
    assert b"No two-way matches yet" in response.data
    assert b"/profile?tab=skills" in response.data


def test_unknown_dashboard_mode_falls_back_to_learner(authenticated_client):
    response = authenticated_client.get("/dashboard?mode=unknown")

    assert response.status_code == 200
    assert b"Find someone to learn from</h1>" in response.data
    assert b'name="mode" value="learner"' in response.data
