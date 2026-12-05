import re

import re

"""Regression tests for Issue #47: searchable By Skill filter."""

def test_search_available_for_everyone(authenticated_client, catalog):
    page = authenticated_client.get(
        "/dashboard?filter=default"
    ).data.decode()
    assert 'id="skill-filter-search"' in page
    assert 'placeholder="Search skills..."' in page
    assert 'value="Python"' in page
    assert 'value="Spanish"' in page


def test_search_available_for_my_profile(authenticated_client, catalog):
    page = authenticated_client.get(
        "/dashboard?filter=profile"
    ).data.decode()
    assert 'id="skill-filter-search"' in page


def test_selected_skills_remain_checked(authenticated_client, catalog):
    page = authenticated_client.get(
        "/dashboard?filter=default&skill=Python&skill=Spanish"
    ).data.decode()
    assert re.search(r'value="Python"\s+checked', page)
    assert re.search(r'value="Spanish"\s+checked', page)
    assert 'By Skill (2)' in page


def test_search_does_not_submit_the_form(authenticated_client, catalog):
    page = authenticated_client.get("/dashboard").data.decode()
    assert 'onchange="this.submit()"' in page
    assert 'id="skill-filter-search" onchange="event.stopPropagation()"' in page
    assert 'search.addEventListener("input"' in page


def test_search_keeps_selected_chips(authenticated_client, catalog):
    page = authenticated_client.get(
        "/dashboard?filter=default&skill=Python"
    ).data.decode()
    assert 'aria-label="Remove Python"' in page
    assert "Clear all" in page
