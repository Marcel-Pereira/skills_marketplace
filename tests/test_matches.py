"""Tests for the Both ways dashboard mode and legacy Matches links."""

from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from app import db
from app.models import User, Skill, Listing


def add_person(username):
    """Create another user in the test database."""
    user = User(
        username=username,
        email=f"{username}@example.com"
    )
    user.set_password("test-password")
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
    """Create users with two-way, one-way and inactive matches."""
    with app.app_context():
        # Skills belonging to the signed-in user.
        add_listing(user_id, "Python", "learn")
        add_listing(user_id, "Spanish", "learn")
        add_listing(user_id, "Arabic", "teach")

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


@pytest.mark.parametrize("path", ["/dashboard?mode=both", "/matches"])
def test_matches_requires_login(client, path):
    """Both the dashboard mode and legacy link require sign-in."""
    response = client.get(path)

    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_matches_shows_two_way_match(
    authenticated_client, matching_people
):
    response = authenticated_client.get("/dashboard?mode=both")

    assert response.status_code == 200
    assert b"<h3>mutual-match</h3>" in response.data


def test_matches_shows_both_skill_lists(
    authenticated_client, matching_people
):
    response = authenticated_client.get("/dashboard?mode=both")

    assert b"Can teach:" in response.data
    assert b"Wants to learn:" in response.data
    assert b"Python</span>" in response.data
    assert b"Spanish</span>" in response.data
    assert b"Arabic</span>" in response.data

    # Unmatched skills should not appear on the card.
    assert b"French</span>" not in response.data


def test_matches_excludes_one_way_matches(
    authenticated_client, matching_people
):
    response = authenticated_client.get("/dashboard?mode=both")

    assert b"teacher-only" not in response.data
    assert b"learner-only" not in response.data


def test_matches_excludes_inactive_listings(
    authenticated_client, matching_people
):
    response = authenticated_client.get("/dashboard?mode=both")

    assert b"inactive-match" not in response.data


def test_matches_excludes_unrelated_people(
    authenticated_client, matching_people
):
    response = authenticated_client.get("/dashboard?mode=both")

    assert b"unrelated-person" not in response.data


def test_matches_displays_each_person_once(
    authenticated_client, matching_people
):
    response = authenticated_client.get("/dashboard?mode=both")

    assert response.data.count(
        b"<h3>mutual-match</h3>"
    ) == 1


def test_matches_excludes_current_user(
    authenticated_client, app, matching_people, user_id
):
    # The user has a skill in both their own lists.
    with app.app_context():
        add_listing(user_id, "Python", "teach")
        db.session.commit()

    response = authenticated_client.get("/dashboard?mode=both")

    assert b"<h3>test-user</h3>" not in response.data


def test_matches_empty_state(authenticated_client):
    response = authenticated_client.get("/dashboard?mode=both")

    assert response.status_code == 200
    assert b"No two-way matches yet" in response.data
    assert b"/profile?tab=skills" in response.data


def test_matches_navigation_link(authenticated_client):
    response = authenticated_client.get("/dashboard")

    assert b'href="/dashboard?mode=both"' in response.data


def test_matches_connect_link(
    authenticated_client, matching_people
):
    response = authenticated_client.get("/dashboard?mode=both")

    assert b'href="/chat/mutual-match"' in response.data


@pytest.mark.parametrize("filters", [
    [],
    [
        ("teach_skill", "Python"), ("teach_skill", "Spanish"),
        ("teach_skill", "Python"), ("learn_skill", "Arabic"),
        ("learn_skill", "Guitar"), ("teach_open", "1"), ("learn_open", "0"),
        ("mode", "sharer"), ("mode", "learner"),
    ],
])
def test_legacy_matches_link_redirects_without_losing_filter_values(
    authenticated_client, filters
):
    response = authenticated_client.get("/matches?" + urlencode(filters))

    assert response.status_code == 302
    destination = urlsplit(response.headers["Location"])
    expected = parse_qs(urlencode(filters))
    expected["mode"] = ["both"]
    assert destination.path == "/dashboard"
    assert parse_qs(destination.query) == expected


def test_unknown_dashboard_mode_falls_back_to_learner(authenticated_client):
    response = authenticated_client.get("/dashboard?mode=unknown")

    assert response.status_code == 200
    assert b"Find someone to learn from</h1>" in response.data
    assert b'name="mode" value="learner"' in response.data
