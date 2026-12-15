"""Both ways filters combine the other person's teaching and learning skills."""

from html.parser import HTMLParser
from urllib.parse import urlencode

import pytest

from app import db
from app.models import Listing, Skill, User


class MatchPage(HTMLParser):
    """Read visible results and dropdown state without relying on HTML spacing."""

    def __init__(self, response):
        super().__init__()
        assert response.status_code == 200
        self.names = []
        self.checked = {}
        self.counts = {}
        self.open = {}
        self.hidden = {}
        self.summaries = []
        self.remove_chips = []
        self.active_links = []
        self.current_links = []
        self.link = None
        self.heading = None
        self.summary = None
        self.option = None
        self.count_text = None
        self.feed(response.get_data(as_text=True))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "h3":
            self.heading = []
        elif tag == "summary":
            self.summary = []
        elif tag == "details" and "filter" in classes:
            self.open[attrs["data-open-name"]] = "open" in attrs
        elif tag == "input":
            if attrs.get("type") == "hidden":
                self.hidden[attrs["name"]] = attrs.get("value", "")
            elif attrs.get("type") == "checkbox":
                name, value = attrs["name"], attrs["value"]
                self.option = (name, value)
                self.checked.setdefault(name, set())
                if "checked" in attrs:
                    self.checked[name].add(value)
        elif tag == "span" and "skill-count" in classes:
            self.count_text = []
        elif tag == "button" and "remove-chip" in classes:
            self.remove_chips.append(attrs)
        elif tag == "a":
            self.link = {"href": attrs.get("href"), "classes": classes, "text": []}

    def handle_data(self, data):
        for target in (self.heading, self.summary, self.count_text):
            if target is not None:
                target.append(data)
        if self.link is not None:
            self.link["text"].append(data)

    def handle_endtag(self, tag):
        if tag == "h3" and self.heading is not None:
            self.names.append("".join(self.heading).strip())
            self.heading = None
        elif tag == "summary" and self.summary is not None:
            self.summaries.append(" ".join("".join(self.summary).split()))
            self.summary = None
        elif tag == "span" and self.count_text is not None:
            self.counts[self.option] = int("".join(self.count_text).strip())
            self.count_text = None
        elif tag == "label":
            self.option = None
        elif tag == "a" and self.link is not None:
            text = "".join(self.link["text"]).strip()
            link = (text, self.link["href"])
            if "active" in self.link["classes"]:
                self.active_links.append(link)
            if "current" in self.link["classes"]:
                self.current_links.append(link)
            self.link = None


@pytest.fixture
def exchange_people(app, catalog, user_id):
    """Add people with different skill exchanges for the two-way filter tests.

    Pytest runs this setup when a test includes exchange_people as an argument,
    even if the test never uses that argument itself.
    """
    with app.app_context():
        skill_ids = {skill.name: skill.id for skill in Skill.query.all()}

        def add_skills(person_id, kind, names, active=True):
            for name in names:
                db.session.add(Listing(
                    user_id=person_id, skill_id=skill_ids[name],
                    type=kind, is_active=active,
                ))

        add_skills(user_id, "learn", ["Python", "Spanish", "Arabic"])
        add_skills(user_id, "teach", ["Guitar", "Piano", "Python"])

        for username, teaches, learns in (
            ("python-teacher", ["Python"], ["Guitar"]),
            ("piano-learner", ["Spanish"], ["Piano"]),
            ("multi-match", ["Python", "Spanish"], ["Guitar", "Piano"]),
            ("python-learner", ["Arabic"], ["Python"]),
            ("one-way-teacher", ["Python"], []),
        ):
            person = User(
                username=username, email=f"{username}@example.test",
                password_hash="unused",
            )
            db.session.add(person)
            db.session.flush()
            add_skills(person.id, "teach", teaches)
            add_skills(person.id, "learn", learns)

        inactive = User(
            username="inactive-match", email="inactive@example.test",
            password_hash="unused",
        )
        db.session.add(inactive)
        db.session.flush()
        add_skills(inactive.id, "teach", ["Python"], active=False)
        add_skills(inactive.id, "learn", ["Piano"])
        db.session.commit()


def match_page(client, **filters):
    return MatchPage(client.get("/dashboard?mode=both&" + urlencode(filters, doseq=True)))


def test_no_selection_shows_all_two_way_matches(authenticated_client, exchange_people):
    page = match_page(authenticated_client)

    assert set(page.names) == {
        "python-teacher", "piano-learner", "multi-match", "python-learner",
    }
    assert page.summaries == ["Teaches", "Wants to learn"]


def test_both_ways_mode_is_selected_and_retained_on_filter_submission(
    authenticated_client, exchange_people
):
    page = match_page(authenticated_client)

    assert page.active_links == [("Both ways", "/dashboard?mode=both")]
    assert page.current_links == [("Dashboard", "/dashboard")]
    assert page.hidden["mode"] == "both"
    assert "filter" not in page.hidden
    assert "skill" not in page.checked


@pytest.mark.parametrize("filters, expected", [
    ({"teach_skill": ["Python"]}, {"python-teacher", "multi-match"}),
    ({"learn_skill": ["Python"]}, {"python-learner"}),
    ({"teach_skill": ["Python", "Arabic"]},
     {"python-teacher", "multi-match", "python-learner"}),
    ({"learn_skill": ["Guitar", "Python"]},
     {"python-teacher", "multi-match", "python-learner"}),
])
def test_each_dropdown_uses_any_selected_skill_in_its_direction(
    authenticated_client, exchange_people, filters, expected
):
    page = match_page(authenticated_client, **filters)

    assert set(page.names) == expected


def test_both_populated_dropdowns_must_match_without_duplicating_people(
    authenticated_client, exchange_people
):
    page = match_page(
        authenticated_client, teach_skill=["Python"], learn_skill=["Piano"],
    )

    assert page.names == ["multi-match"]
    assert page.names.count("multi-match") == 1
    assert page.checked == {"teach_skill": {"Python"}, "learn_skill": {"Piano"}}
    assert page.remove_chips == []


@pytest.mark.parametrize("teaching, learning, expected", [
    (["Python", "Arabic"], ["Guitar", "Python"],
     {"python-teacher", "multi-match", "python-learner"}),
    (["Arabic"], ["Piano"], set()),
])
def test_combined_filters_match_any_skill_within_each_populated_dropdown(
    authenticated_client, exchange_people, teaching, learning, expected
):
    page = match_page(
        authenticated_client, teach_skill=teaching, learn_skill=learning,
    )

    assert set(page.names) == expected


def test_options_keep_directional_counts_independent_of_selection(
    authenticated_client, exchange_people
):
    page = match_page(authenticated_client, teach_skill=["Arabic"])

    assert page.counts == {
        ("teach_skill", "Python"): 2,
        ("teach_skill", "Spanish"): 2,
        ("teach_skill", "Arabic"): 1,
        ("learn_skill", "Guitar"): 2,
        ("learn_skill", "Piano"): 2,
        ("learn_skill", "Python"): 1,
    }


@pytest.mark.parametrize("learning", [[], ["Piano"]])
def test_zero_count_selection_remains_clearable_and_does_not_show_everyone(
    authenticated_client, exchange_people, learning
):
    page = match_page(
        authenticated_client, teach_skill=["French"], learn_skill=learning,
    )

    assert page.names == []
    assert page.checked["teach_skill"] == {"French"}
    assert page.counts[("teach_skill", "French")] == 0


def test_dropdown_open_states_are_independent(authenticated_client, exchange_people):
    page = match_page(
        authenticated_client, teach_skill=["Python"], learn_skill=["Piano"],
        teach_open="0", learn_open="1",
    )

    assert page.open == {"teach_open": False, "learn_open": True}
    assert page.hidden["teach_open"] == "0"
    assert page.hidden["learn_open"] == "1"


def test_multiple_selections_are_summarized_without_filter_chips(
    authenticated_client, exchange_people
):
    page = match_page(authenticated_client, teach_skill=["Python", "Spanish"])

    assert page.summaries == ["Teaches (2)", "Wants to learn"]
    assert page.remove_chips == []
