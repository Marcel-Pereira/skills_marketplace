"""Both dashboard modes show usable points outside the navigation."""

import re

import pytest

from app import db
from app.models import User


@pytest.mark.parametrize("mode", ["learner", "sharer"])
@pytest.mark.parametrize(
    "points,reserved,expected",
    [
        (3, 0, "3 points available"),
        (3, 1, "2 points available · 1 reserved"),
        (3, 2, "1 point available · 2 reserved"),
        (3, 3, "0 points available · 3 reserved"),
        (0, 0, "0 points available"),
    ],
)
def test_dashboard_shows_available_points_and_links_to_lessons(
    app, authenticated_client, user_id, mode, points, reserved, expected
):
    with app.app_context():
        user = db.session.get(User, user_id)
        user.points = points
        user.reserved_points = reserved
        db.session.commit()

    response = authenticated_client.get(f"/dashboard?mode={mode}")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    navigation = re.search(r"<nav\b[^>]*>(.*?)</nav>", page, re.DOTALL)
    assert navigation is not None
    assert "points-balance" not in navigation.group(1)
    assert "nav-points" not in navigation.group(1)
    link = re.search(
        r'<a\b[^>]*class="points-balance"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
        page,
        re.DOTALL,
    )
    assert link is not None
    assert " ".join(link.group(2).split()) == expected
    details = authenticated_client.get(link.group(1))
    assert details.status_code == 200
    assert "Your lessons" in details.get_data(as_text=True)
