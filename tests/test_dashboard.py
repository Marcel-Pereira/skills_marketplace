"""People shown by the Learner and Sharer dashboard filters."""

import re
from urllib.parse import urlencode

import pytest

from app import db
from app.models import Listing, Skill, User


@pytest.fixture
def matching_people(app, catalog, user_id):
    """Add people and skills for the dashboard to read from the test database.

    Pytest runs this setup when a test includes matching_people as an argument,
    even if the test never uses that argument itself.
    """
    with app.app_context():
        skills = {skill.name: skill.id for skill in Skill.query.all()}

        def add_listings(person_id, listing_type, names, active=True):
            db.session.add_all([
                Listing(user_id=person_id, skill_id=skills[name],
                        type=listing_type, is_active=active)
                for name in names
            ])

        # Spanish in both lists makes the signed-in user a potential self-match.
        add_listings(user_id, "learn", ["Spanish", "Guitar"])
        add_listings(user_id, "teach", ["Python", "Statistics", "Spanish"])
        for name, teaches, learns, active in (
            ("a-single-match", ["Guitar"], ["Statistics"], True),
            ("multi-match", ["Spanish", "Guitar"], ["Python", "Statistics"], True),
            ("outside-profile", ["Mandarin Chinese"], ["Mandarin Chinese"], True),
            ("inactive-person", ["Spanish"], ["Python"], False),
        ):
            person = User(username=name, email=f"{name}@example.test", password_hash="unused")
            db.session.add(person)
            db.session.flush()
            add_listings(person.id, "teach", teaches, active)
            add_listings(person.id, "learn", learns, active)
        db.session.commit()


def dashboard(client, **filters):
    response = client.get("/dashboard?" + urlencode(filters, doseq=True))
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    return re.findall(r"<h3>(.*?)</h3>", html), html


@pytest.mark.parametrize("mode", ["learner", "sharer"])
def test_profile_matches_are_unique_ranked_and_exclude_ineligible_people(
    authenticated_client, matching_people, mode
):
    names, _ = dashboard(authenticated_client, mode=mode, filter="profile")

    # The weaker match comes first alphabetically.
    assert names == ["multi-match", "a-single-match"]


@pytest.mark.parametrize("mode", ["learner", "sharer"])
def test_everyone_includes_people_outside_my_profile(authenticated_client, matching_people, mode):
    names, _ = dashboard(authenticated_client, mode=mode, filter="default")

    assert set(names) == {"multi-match", "a-single-match", "outside-profile"}


@pytest.mark.parametrize("mode, primary_filter, skill, expected", [
    ("learner", "default", "Spanish", ["multi-match"]),
    ("learner", "skill", "Guitar", ["a-single-match", "multi-match"]),
    ("sharer", "default", "Python", ["multi-match"]),
    ("sharer", "skill", "Mandarin Chinese", ["outside-profile"]),
])
def test_selected_skill_uses_the_correct_direction(
    authenticated_client, matching_people, mode, primary_filter, skill, expected
):
    names, _ = dashboard(authenticated_client, mode=mode, filter=primary_filter, skill=skill)

    assert names == expected


def test_multiple_skills_match_any_selected_skill(authenticated_client, matching_people):
    names, _ = dashboard(
        authenticated_client, mode="learner", skill=["Spanish", "Mandarin Chinese"]
    )

    assert set(names) == {"multi-match", "outside-profile"}


def test_skill_selection_narrows_my_profile_and_preserves_the_primary_filter(
    authenticated_client, matching_people
):
    names, html = dashboard(
        authenticated_client, filter="profile", skill=["Spanish", "Mandarin Chinese"]
    )

    assert names == ["multi-match"]
    assert 'name="filter" value="profile"' in html
    assert 'name="skill" value="Mandarin Chinese"' not in html


def test_removing_a_skill_keeps_the_other_result_filter(authenticated_client, matching_people):
    names, html = dashboard(
        authenticated_client, skill=["Spanish", "Guitar"], remove_skill="Guitar"
    )

    assert names == ["multi-match"]
    assert re.search(r'name="skill" value="Spanish"\s+checked', html)
    assert not re.search(r'name="skill" value="Guitar"\s+checked', html)


def test_deactivating_one_skill_keeps_the_person_available_for_their_other_skills(
    app, authenticated_client, matching_people
):
    with app.app_context():
        person = User.query.filter_by(username="multi-match").one()
        spanish = Skill.query.filter_by(name="Spanish").one()
        Listing.query.filter_by(user_id=person.id, type="teach", skill_id=spanish.id).one().is_active = False
        db.session.commit()

    assert dashboard(authenticated_client, skill="Spanish")[0] == []
    assert dashboard(authenticated_client, skill="Guitar")[0] == ["a-single-match", "multi-match"]


@pytest.mark.parametrize("mode", ["learner", "sharer"])
def test_empty_profile_has_no_personalized_matches(
    app, authenticated_client, matching_people, user_id, mode
):
    with app.app_context():
        Listing.query.filter_by(user_id=user_id).delete()
        db.session.commit()

    names, html = dashboard(authenticated_client, mode=mode, filter="profile")

    assert names == []
    assert "No one matches these skills yet" in html


def test_connect_opens_the_matching_persons_chat(authenticated_client, matching_people):
    _, html = dashboard(authenticated_client, skill="Spanish")

    assert 'href="/chat/multi-match"' in html
    chat = authenticated_client.get("/chat/multi-match")
    assert chat.status_code == 200
    assert b"multi-match" in chat.data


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
