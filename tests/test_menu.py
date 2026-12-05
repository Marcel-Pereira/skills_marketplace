"""The top menu marks the section you're on."""

import re

import pytest


def current_items(page):
    return re.findall(r'<a [^>]*class="current"[^>]*>([^<]+)</a>', page)


@pytest.mark.parametrize("path,expected", [
    ("/dashboard", ["Dashboard"]),
    ("/messages", ["Messages"]),
    ("/lessons", ["Lessons"]),
    ("/profile", ["Profile"]),
])
def test_menu_marks_the_current_section(authenticated_client, path, expected):
    page = authenticated_client.get(path).get_data(as_text=True)
    assert current_items(page) == expected
