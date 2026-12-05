"""Regression tests for the searchable By Skill filter."""

from html.parser import HTMLParser
from urllib.parse import urlencode

import pytest

from app import db
from app.models import Listing, Skill, User


class SkillFilter(HTMLParser):
    """Read the rendered form without depending on whitespace or attribute order."""

    def __init__(self, response):
        super().__init__()
        assert response.status_code == 200
        self.html = response.get_data(as_text=True)
        self.skills = {}
        self.checked = set()
        self.chips = set()
        self.hidden = {}
        self.search = None
        self.open = False
        self.in_form = False
        self.row_skill = None
        self.count_text = None
        self.feed(self.html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "form":
            self.in_form = "skill-filter" in classes
        if not self.in_form:
            return
        if tag == "details" and "filter" in classes:
            self.open = "open" in attrs
        elif tag == "input":
            if attrs.get("type") == "hidden":
                self.hidden[attrs["name"]] = attrs["value"]
            elif attrs.get("id") == "skill-filter-search":
                self.search = attrs
            elif attrs.get("type") == "checkbox" and attrs.get("name") == "skill":
                self.row_skill = attrs["value"]
                self.skills[self.row_skill] = None
                if "checked" in attrs:
                    self.checked.add(self.row_skill)
        elif tag == "span" and "skill-count" in classes:
            self.count_text = []
        elif tag == "button" and "remove-chip" in classes:
            self.chips.add(attrs["value"])

    def handle_data(self, data):
        if self.count_text is not None:
            self.count_text.append(data)

    def handle_endtag(self, tag):
        if tag == "span" and self.count_text is not None:
            self.skills[self.row_skill] = int("".join(self.count_text).strip())
            self.count_text = None
        elif tag == "label":
            self.row_skill = None
        elif tag == "form":
            self.in_form = False


@pytest.fixture
def available_skills(app, catalog, user_id):
    """Two active people, inactive listings, and the account's own listings."""
    with app.app_context():
        skills = {skill.name: skill.id for skill in Skill.query.all()}
        for username, teaches, learns, active in (
            ("person-one", ["Python", "Spanish"], ["Guitar"], True),
            ("person-two", ["Python"], ["Guitar", "Piano"], True),
            ("inactive-person", ["Rust"], ["French"], False),
        ):
            person = User(username=username, email=f"{username}@example.test")
            person.set_password("test-password")
            db.session.add(person)
            db.session.flush()
            for kind, names in (("teach", teaches), ("learn", learns)):
                for name in names:
                    db.session.add(Listing(
                        user_id=person.id, skill_id=skills[name],
                        type=kind, is_active=active,
                    ))

        # Own listings must neither add options nor inflate the people counts.
        for kind, names in (
            ("teach", ["Python", "Java", "Guitar"]),
            ("learn", ["Guitar", "Chess", "Python"]),
        ):
            for name in names:
                db.session.add(Listing(
                    user_id=user_id, skill_id=skills[name], type=kind,
                ))
        db.session.commit()


def test_search_available_for_everyone(authenticated_client, available_skills):
    page = SkillFilter(authenticated_client.get("/dashboard?filter=default"))
    assert page.search["type"] == "search"
    assert page.search["placeholder"] == "Search skills..."
    assert set(page.skills) == {"Python", "Spanish"}


@pytest.mark.parametrize("mode, expected", [
    ("learner", {"Python": 2, "Spanish": 1}),
    ("sharer", {"Guitar": 2, "Piano": 1}),
])
def test_skill_options_count_other_active_people_in_the_right_direction(
    authenticated_client, available_skills, mode, expected
):
    page = SkillFilter(authenticated_client.get(f"/dashboard?mode={mode}"))
    assert page.skills == expected


@pytest.mark.parametrize("mode, expected", [
    ("learner", {"Python": 2}),
    ("sharer", {"Guitar": 2}),
])
def test_my_profile_only_offers_own_skills_with_available_people(
    authenticated_client, available_skills, mode, expected
):
    page = SkillFilter(authenticated_client.get(
        f"/dashboard?mode={mode}&filter=profile"
    ))
    assert page.skills == expected


def test_picked_skill_stays_available_when_its_last_person_disappears(
    app, authenticated_client, available_skills
):
    with app.app_context():
        spanish = Skill.query.filter_by(name="Spanish").one()
        listing = Listing.query.filter_by(skill_id=spanish.id, type="teach").one()
        listing.is_active = False
        db.session.commit()

    page = SkillFilter(authenticated_client.get("/dashboard?skill=Spanish"))
    assert page.skills == {"Python": 2, "Spanish": 0}
    assert page.checked == {"Spanish"}
    assert page.chips == {"Spanish"}


@pytest.mark.parametrize("filter_mode, message", [
    ("default", "No skills available."),
    ("profile", "No skills on your profile yet."),
])
def test_empty_skill_message_depends_on_primary_filter(
    authenticated_client, catalog, filter_mode, message
):
    page = SkillFilter(authenticated_client.get(f"/dashboard?filter={filter_mode}"))
    assert page.skills == {}
    assert page.search is not None
    assert message in page.html


<<<<<<< Updated upstream
def test_empty_my_profile_message_when_nobody_shares_my_skills(
    app, authenticated_client, catalog, user_id
):
    with app.app_context():
        python = Skill.query.filter_by(name="Python").one()
        db.session.add(Listing(user_id=user_id, skill_id=python.id, type="learn"))
        db.session.commit()

    page = SkillFilter(authenticated_client.get("/dashboard?filter=profile"))
    assert page.skills == {}
=======
@pytest.mark.parametrize("mode", ["learner", "sharer"])
def test_empty_skill_message_for_profile_without_matches(
    authenticated_client, catalog, mode
):
    response = authenticated_client.post("/profile", data={
        "learns": ["Python", "Spanish", "Cooking"],
        "teaches": ["Guitar", "Piano", "Chess"],
    })
    assert response.status_code == 302

    page = SkillFilter(authenticated_client.get(
        f"/dashboard?filter=profile&mode={mode}"
    ))
    assert page.skills == {}
    assert page.search is not None
>>>>>>> Stashed changes
    assert "No one matches your profile skills yet." in page.html


def test_search_available_for_my_profile(authenticated_client, catalog):
    page = SkillFilter(authenticated_client.get("/dashboard?filter=profile"))
    assert page.search is not None


def test_selected_skills_remain_checked(authenticated_client, catalog):
    page = SkillFilter(authenticated_client.get(
        "/dashboard?filter=default&skill=Python&skill=Spanish"
    ))
    assert page.checked == {"Python", "Spanish"}
    assert page.skills == {"Python": 0, "Spanish": 0}
    assert "By Skill (2)" in page.html


def test_search_does_not_submit_the_form(authenticated_client, catalog):
    page = authenticated_client.get("/dashboard").get_data(as_text=True)
    assert 'onchange="this.submit()"' in page
    assert 'id="skill-filter-search" onchange="event.stopPropagation()"' in page
    assert 'search.addEventListener("input"' in page


def test_search_keeps_selected_chips(authenticated_client, catalog):
    page = SkillFilter(authenticated_client.get(
        "/dashboard?filter=default&skill=Python"
    ))
    assert page.chips == {"Python"}
    assert "Clear all" in page.html


@pytest.mark.parametrize("selected, open_value, expected", [
    ([], None, False),
    (["Python"], None, True),
    (["Python"], "0", False),
    (["Python"], "1", True),
    ([], "0", False),
    ([], "1", True),
    (["Python"], "", True),
    ([], "", False),
    (["Python"], "invalid", True),
    ([], "invalid", False),
])
def test_explicit_dropdown_state_overrides_selected_skills(
    authenticated_client, catalog, selected, open_value, expected
):
    params = [("skill", skill) for skill in selected]
    if open_value is not None:
        params.append(("open", open_value))
    page = SkillFilter(authenticated_client.get("/dashboard?" + urlencode(params)))
    assert page.open is expected
    assert page.hidden["open"] == ("1" if expected else "0")
    assert page.checked == set(selected)


@pytest.mark.parametrize("selected, remaining", [
    (["Python", "Spanish"], {"Spanish"}),
    (["Python"], set()),
])
@pytest.mark.parametrize("open_value", [None, "0", "1"])
def test_removing_a_skill_preserves_explicit_dropdown_state(
    authenticated_client, catalog, selected, remaining, open_value
):
    params = [("skill", skill) for skill in selected]
    params.append(("remove_skill", "Python"))
    if open_value is not None:
        params.append(("open", open_value))
    page = SkillFilter(authenticated_client.get("/dashboard?" + urlencode(params)))
    expected_open = bool(remaining) if open_value is None else open_value == "1"
    assert page.checked == remaining
    assert page.chips == remaining
    assert page.open is expected_open
    assert page.hidden["open"] == ("1" if expected_open else "0")


def test_enter_in_search_does_not_submit_the_form(authenticated_client, catalog):
    page = authenticated_client.get("/dashboard?filter=default&skill=Python").data.decode()
    assert "if (event.key === 'Enter') event.preventDefault()" in page
