"""Optional public profile details on Learner, Sharer and Both ways cards (#45)."""
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from app import db
from app.models import Listing, Skill, User
from app.profile_forms import about_person


WINTER = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
SUMMER = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)
CARD_PAGES = ["/dashboard?mode=learner", "/dashboard?mode=sharer", "/dashboard?mode=both"]


def person(country=None, zone=None):
    return SimpleNamespace(country_code=country, timezone=zone)


@pytest.mark.parametrize(
    "country,zone,expected",
    [
        (None, None, ""),
        ("", "", ""),
        ("ES", None, "Spain"),
        (None, "Europe/Madrid", "1:00 PM local time"),
        ("ES", "Europe/Madrid", "Spain · 1:00 PM local time"),
        (None, "UTC", "12:00 PM local time"),
        ("AN", "Legacy/Timezone", ""),
        ("ES", "Legacy/Timezone", "Spain"),
    ],
)
def test_about_person_omits_missing_or_legacy_details(country, zone, expected):
    assert about_person(person(country, zone), WINTER) == expected


@pytest.mark.parametrize(
    "zone,now,expected",
    [
        ("Europe/Madrid", WINTER, "1:00 PM local time"),
        ("Europe/Madrid", SUMMER, "2:00 PM local time"),
        ("America/New_York", WINTER, "7:00 AM local time"),
        ("America/New_York", SUMMER, "8:00 AM local time"),
    ],
)
def test_local_time_accounts_for_daylight_saving(zone, now, expected):
    assert about_person(person(zone=zone), now) == expected


@pytest.mark.parametrize(
    "zone,instant,expected",
    [
        ("UTC", "2026-01-15T00:00:00+00:00", "12:00 AM local time"),
        ("UTC", "2026-01-15T12:00:00+00:00", "12:00 PM local time"),
        ("UTC", "2026-01-15T01:07:00+00:00", "1:07 AM local time"),
        ("UTC", "2026-01-15T13:07:00+00:00", "1:07 PM local time"),
        # Local clocks can be on the next or previous day relative to UTC.
        ("Europe/Madrid", "2026-01-15T23:30:00+00:00", "12:30 AM local time"),
        ("America/New_York", "2026-01-15T02:15:00+00:00", "9:15 PM local time"),
        ("Asia/Kathmandu", "2026-01-15T12:00:00+00:00", "5:45 PM local time"),
    ],
)
def test_local_time_uses_twelve_hour_clock(zone, instant, expected):
    assert about_person(person(zone=zone), datetime.fromisoformat(instant)) == expected


@pytest.fixture
def matching_person(app, catalog, user_id):
    """Create a two-way match so the same person appears on every dashboard mode."""
    with app.app_context():
        other = User(username="carmen", email="carmen@example.test")
        other.set_password("password123")
        db.session.add(other)
        db.session.flush()
        python = Skill.query.filter_by(name="Python").one()
        spanish = Skill.query.filter_by(name="Spanish").one()
        db.session.add_all([
            Listing(user_id=user_id, skill_id=python.id, type="learn"),
            Listing(user_id=user_id, skill_id=spanish.id, type="teach"),
            Listing(user_id=other.id, skill_id=python.id, type="teach"),
            Listing(user_id=other.id, skill_id=spanish.id, type="learn"),
        ])
        db.session.commit()
        return other.id


@pytest.mark.parametrize("path", CARD_PAGES)
def test_cards_show_public_details_and_escape_bio(
    app, authenticated_client, matching_person, path
):
    with app.app_context():
        other = db.session.get(User, matching_person)
        other.country_code = "ES"
        other.timezone = "Europe/Madrid"
        other.bio = "Designer <script>alert('hello')</script> & teacher."
        other.date_of_birth = date(1987, 5, 19)
        db.session.commit()

    response = authenticated_client.get(path)
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Spain · " in page and " local time" in page
    assert "ahead of you" not in page and "behind you" not in page
    assert 'class="person-meta"' in page
    assert "<h3>carmen</h3>" in page
    assert page.count('<button type="button" class="person-bio">') == 1
    assert page.count('<span class="bio-text">Designer &lt;script&gt;') == 1
    assert page.count("&amp; teacher.</span>") == 1
    assert page.count('<span class="bio-toggle-label" hidden>Read more</span>') == 1
    assert '<span class="bio-toggle-label">Show less</span>' not in page
    assert "aria-expanded" not in page
    assert 'src="/static/js/profile-cards.js"' in page
    assert "<script>alert(" not in page
    assert "1987" not in page and "date_of_birth" not in page
    assert 'href="/chat/carmen"' in page


@pytest.mark.parametrize("path", CARD_PAGES)
@pytest.mark.parametrize(
    "profile,has_meta,has_bio",
    [
        ({}, False, False),
        ({"country_code": "ES"}, True, False),
        ({"timezone": "Europe/Madrid"}, True, False),
        ({"bio": "I enjoy teaching."}, False, True),
        ({"bio": " \n\t "}, False, False),
        ({"country_code": "AN", "timezone": "Legacy/Timezone"}, False, False),
    ],
)
def test_cards_only_render_filled_public_fields(
    app, authenticated_client, matching_person, path, profile, has_meta, has_bio
):
    with app.app_context():
        other = db.session.get(User, matching_person)
        # A private birthday alone must not produce public metadata.
        other.date_of_birth = date(1987, 5, 19)
        for field, value in profile.items():
            setattr(other, field, value)
        db.session.commit()

    response = authenticated_client.get(path)
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert ('class="person-meta"' in page) is has_meta
    assert ('<button type="button" class="person-bio">' in page) is has_bio
    assert "1987" not in page and "Legacy/Timezone" not in page
    assert 'href="/chat/carmen"' in page
    assert "<h3>carmen</h3>" in page
    if has_bio:
        assert "I enjoy teaching." in page
