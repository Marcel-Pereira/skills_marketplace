from datetime import date, timedelta
import re
from urllib.parse import parse_qs, urlsplit

import pytest

from app import db
from app.models import User
from app.routes import save_user_skills


PROFILE_FIELDS = ("bio", "country_code", "timezone", "date_of_birth")


def profile_values(app, user_id):
    with app.app_context():
        user = db.session.get(User, user_id)
        return {field: getattr(user, field) for field in PROFILE_FIELDS}


@pytest.fixture
def saved_profile(app, user_id):
    """Save personal details for the test user and return those values."""
    values = {
        "bio": "I enjoy learning languages.",
        "country_code": "AR",
        "timezone": "America/Argentina/Buenos_Aires",
        "date_of_birth": date(1995, 6, 15),
    }
    with app.app_context():
        user = db.session.get(User, user_id)
        for field, value in values.items():
            setattr(user, field, value)
        db.session.commit()
    return values


@pytest.fixture
def sample_skills(app, catalog, user_id):
    """Save learning and teaching choices for the test user and return them."""
    values = {"learns": ["Guitar", "Piano", "Spanish"], "teaches": ["Marketing", "Python", "Statistics"]}
    with app.app_context():
        user = db.session.get(User, user_id)
        save_user_skills(user, "learn", values["learns"], commit=False)
        save_user_skills(user, "teach", values["teaches"])
    return values


@pytest.fixture
def legacy_profile(app, user_id, saved_profile):
    """Save old country and timezone values to check they survive a profile edit."""
    values = {**saved_profile, "country_code": "AN", "timezone": "Legacy/Timezone"}
    with app.app_context():
        user = db.session.get(User, user_id)
        user.country_code = values["country_code"]
        user.timezone = values["timezone"]
        db.session.commit()
    return values


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_profile_requires_login(client, method):
    response = client.open("/profile", method=method, data={"section": "details"})

    assert response.status_code == 302
    destination = urlsplit(response.headers["Location"])
    assert destination.path == "/login"
    assert parse_qs(destination.query)["next"] == ["/profile"]


@pytest.mark.parametrize("query", ["", "?tab=unknown"])
def test_missing_or_unknown_profile_tab_opens_skills(authenticated_client, query):
    page = authenticated_client.get("/profile" + query).get_data(as_text=True)

    active_link = re.search(r'<a\b[^>]*href="/profile\?tab=skills"[^>]*>', page)
    assert 'aria-current="page"' in active_link.group()


def test_skills_picker_opens_on_learn(authenticated_client):
    page = authenticated_client.get("/profile?tab=skills").get_data(as_text=True)

    assert re.search(r'id="view-learns"\s+checked', page)


def test_skills_switch_stays_on_share_after_a_search(authenticated_client, catalog):
    page = authenticated_client.post("/profile?tab=skills", data={
        "section": "skills", "skills_view": "teaches", "action": "search", "teaches_q": "py",
    }).get_data(as_text=True)
    assert re.search(r'id="view-teaches"\s+checked', page)


def test_personal_details_tab_contains_only_its_form(authenticated_client):
    response = authenticated_client.get("/profile?tab=details")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    active_link = re.search(r'<a\b[^>]*href="/profile\?tab=details"[^>]*>', page)
    assert 'aria-current="page"' in active_link.group()
    assert 'name="section" value="details"' in page
    assert 'name="learns"' not in page
    for field in PROFILE_FIELDS:
        assert f'name="{field}"' in page


def test_skills_tab_contains_only_its_form(authenticated_client, catalog):
    response = authenticated_client.get("/profile?tab=skills")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    active_link = re.search(r'<a\b[^>]*href="/profile\?tab=skills"[^>]*>', page)
    assert 'aria-current="page"' in active_link.group()
    assert 'name="section" value="skills"' in page
    assert 'name="learns"' in page
    assert 'name="teaches"' in page
    assert 'name="bio"' not in page


def test_personal_details_are_populated_from_saved_account(
    authenticated_client, saved_profile
):
    page = authenticated_client.get("/profile?tab=details").get_data(as_text=True)

    assert saved_profile["bio"] in page
    assert 'value="1995-06-15"' in page
    assert re.search(r'<option\b[^>]*value="AR"[^>]*selected', page)
    assert re.search(
        r'<option\b[^>]*value="America/Argentina/Buenos_Aires"[^>]*selected', page
    )


def test_profile_save_persists_normalized_details(authenticated_client, app, user_id):
    response = authenticated_client.post(
        "/profile",
        data={
            "section": "details",
            "bio": "  Learning Flask and Spanish.  ",
            "country_code": " ar ",
            "timezone": "America/Argentina/Buenos_Aires",
            "date_of_birth": "2000-01-02",
        },
    )

    assert response.status_code == 302
    assert response.headers["Location"] == "/profile?tab=details"
    assert profile_values(app, user_id) == {
        "bio": "Learning Flask and Spanish.",
        "country_code": "AR",
        "timezone": "America/Argentina/Buenos_Aires",
        "date_of_birth": date(2000, 1, 2),
    }
    page = authenticated_client.get(response.headers["Location"]).get_data(as_text=True)
    assert "Profile saved." in page


def test_details_submission_ignores_skill_fields(
    authenticated_client, sample_skills, saved_skills
):
    response = authenticated_client.post("/profile", data={
        "section": "details", "bio": "Updated bio",
        "learns": ["Cooking"], "teaches": ["Design"],
    })

    assert response.status_code == 302
    assert saved_skills("learn") == sample_skills["learns"]
    assert saved_skills("teach") == sample_skills["teaches"]


def test_explicitly_empty_personal_fields_are_cleared(
    authenticated_client, app, user_id, saved_profile
):
    response = authenticated_client.post(
        "/profile", data={"section": "details", **dict.fromkeys(PROFILE_FIELDS, " ")}
    )

    assert response.status_code == 302
    assert profile_values(app, user_id) == dict.fromkeys(PROFILE_FIELDS)


def test_omitted_personal_fields_keep_existing_values(
    authenticated_client, app, user_id, saved_profile
):
    response = authenticated_client.post(
        "/profile", data={"section": "details", "bio": "Updated bio"}
    )

    assert response.status_code == 302
    assert profile_values(app, user_id) == {**saved_profile, "bio": "Updated bio"}


def test_existing_legacy_country_and_timezone_are_populated(
    authenticated_client, legacy_profile
):
    page = authenticated_client.get("/profile?tab=details").get_data(as_text=True)
    for field in ("country_code", "timezone"):
        value = legacy_profile[field]
        assert re.search(rf'<option\b[^>]*value="{value}"[^>]*selected', page)


def test_unchanged_legacy_country_and_timezone_are_accepted(
    authenticated_client, app, user_id, legacy_profile
):
    response = authenticated_client.post(
        "/profile", data={
            "section": "details", "bio": "New bio",
            "country_code": legacy_profile["country_code"],
            "timezone": legacy_profile["timezone"],
        }
    )

    assert response.status_code == 302
    assert profile_values(app, user_id) == {**legacy_profile, "bio": "New bio"}


@pytest.mark.parametrize(
    "field,value",
    [
        ("country_code", "ZZ"),
        ("timezone", "Mars/Olympus_Mons"),
        ("date_of_birth", "not-a-date"),
        ("date_of_birth", "2000-02-30"),
        ("date_of_birth", "20000102"),
        ("date_of_birth", (date.today() + timedelta(days=1)).isoformat()),
    ],
)
def test_invalid_personal_fields_prevent_partial_save(
    authenticated_client, app, user_id, saved_profile, field, value
):
    response = authenticated_client.post(
        "/profile",
        data={
            "section": "details",
            "bio": "Unsaved bio",
            "country_code": "US",
            "timezone": "Europe/London",
            "date_of_birth": "2000-01-02",
            field: value,
        },
    )
    assert response.status_code == 400
    assert profile_values(app, user_id) == saved_profile


def test_invalid_personal_details_are_redisplayed_escaped(authenticated_client):
    response = authenticated_client.post("/profile", data={
        "section": "details", "bio": "Unsaved bio <script>",
        "date_of_birth": "not-a-date",
    })
    page = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "Unsaved bio &lt;script&gt;" in page
    assert "Unsaved bio <script>" not in page
    assert 'value="not-a-date"' in page


@pytest.mark.parametrize("field,value", [
    ("country_code", "ZZ"),
    ("timezone", "Mars/Olympus_Mons"),
    ("date_of_birth", "not-a-date"),
])
def test_invalid_personal_field_has_an_accessible_error(
    authenticated_client, field, value
):
    response = authenticated_client.post(
        "/profile", data={"section": "details", field: value}
    )
    page = response.get_data(as_text=True)

    assert response.status_code == 400
    assert value in page
    control = re.search(rf'<(?:input|select|textarea)\b[^>]*id="{field}"[^>]*>', page)
    assert control is not None
    assert 'aria-invalid="true"' in control.group()
    error = re.search(rf'<[^>]*id="{field}-error"[^>]*>', page)
    assert error is not None
    assert 'role="alert"' in error.group()


def test_birth_date_today_is_allowed(authenticated_client, app, user_id):
    response = authenticated_client.post(
        "/profile", data={"section": "details", "date_of_birth": date.today().isoformat()}
    )

    assert response.status_code == 302
    assert profile_values(app, user_id)["date_of_birth"] == date.today()


def test_personal_details_are_isolated_to_the_signed_in_account(
    authenticated_client, app, user_id, saved_profile
):
    with app.app_context():
        other_user = User(
            email="other@example.com",
            username="other-user",
            bio="Another account's bio",
            country_code="US",
            timezone="America/New_York",
            date_of_birth=date(1980, 1, 1),
        )
        other_user.set_password("another-password")
        db.session.add(other_user)
        db.session.commit()
        other_user_id = other_user.id
    other_values = profile_values(app, other_user_id)

    response = authenticated_client.post(
        "/profile",
        data={"section": "details", "bio": "My new bio", "user_id": other_user_id},
    )

    assert response.status_code == 302
    assert profile_values(app, user_id) == {**saved_profile, "bio": "My new bio"}
    assert profile_values(app, other_user_id) == other_values


def test_legacy_submission_without_section_saves_both_skill_lists(
    authenticated_client, catalog, saved_skills
):
    response = authenticated_client.post("/profile", data={
        "learns": ["Cooking", "Drawing", "Photography"],
        "teaches": ["Chess", "Excel", "Graphic Design"],
    })

    assert response.status_code == 302
    assert saved_skills("learn") == ["Cooking", "Drawing", "Photography"]
    assert saved_skills("teach") == ["Chess", "Excel", "Graphic Design"]


@pytest.mark.parametrize("filter_skills,destination", [
    (False, "/dashboard"),
    (True, "/dashboard?mode=learner&filter=profile"),
])
def test_skill_save_redirects_to_the_requested_dashboard(
    authenticated_client, sample_skills, filter_skills, destination
):
    data = {"section": "skills", **sample_skills}
    if filter_skills:
        data["then"] = "filter"
    response = authenticated_client.post("/profile", data=data)

    assert response.status_code == 302
    assert response.headers["Location"] == destination


def test_skill_submission_ignores_personal_fields(
    authenticated_client, app, user_id, saved_profile, sample_skills
):
    response = authenticated_client.post("/profile", data={
        "section": "skills", **sample_skills,
        "bio": "Do not save this from the skills form", "country_code": "US",
    })

    assert response.status_code == 302
    assert profile_values(app, user_id) == saved_profile


def test_skill_save_failure_rolls_back_both_lists_and_allows_retry(
    authenticated_client, sample_skills, saved_skills, monkeypatch
):
    changes = {
        "section": "skills",
        "learns": ["Cooking", "Drawing", "Photography"],
        "teaches": ["Chess", "Excel", "Graphic Design"],
    }

    def fail_second_save(user, listing_type, skill_names, commit=True):
        save_user_skills(user, listing_type, skill_names, commit=commit)
        if listing_type == "teach":
            db.session.flush()
            raise RuntimeError("second skill save failed")

    with monkeypatch.context() as patch:
        patch.setattr("app.routes.save_user_skills", fail_second_save)
        with pytest.raises(RuntimeError, match="second skill save failed"):
            authenticated_client.post("/profile", data=changes)

    assert saved_skills("learn") == sample_skills["learns"]
    assert saved_skills("teach") == sample_skills["teaches"]

    response = authenticated_client.post("/profile", data=changes)

    assert response.status_code == 302
    assert saved_skills("learn") == changes["learns"]
    assert saved_skills("teach") == changes["teaches"]


def test_unknown_section_does_not_save_any_profile_or_skills(
    authenticated_client, app, user_id, saved_profile, sample_skills, saved_skills
):
    response = authenticated_client.post(
        "/profile", data={"section": "unknown", "bio": "Unsaved", "learns": ["Cooking"]}
    )

    assert response.status_code == 400
    assert profile_values(app, user_id) == saved_profile
    assert saved_skills("learn") == sample_skills["learns"]
    assert saved_skills("teach") == sample_skills["teaches"]
