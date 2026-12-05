"""The navigation shows how many saved points the signed-in user can use."""

import re

import pytest

from app import db
from app.models import User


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
def test_navigation_shows_available_points_and_links_to_lessons(
    app, authenticated_client, user_id, points, reserved, expected
):
    with app.app_context():
        user = db.session.get(User, user_id)
        user.points = points
        user.reserved_points = reserved
        db.session.commit()

    response = authenticated_client.get("/dashboard")
    assert response.status_code == 200
    link = re.search(
        r'<a\b[^>]*class="points-balance"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
        response.get_data(as_text=True),
        re.DOTALL,
    )
    assert link is not None
    assert " ".join(link.group(2).split()) == expected
    details = authenticated_client.get(link.group(1))
    assert details.status_code == 200
    assert "Your lessons" in details.get_data(as_text=True)
