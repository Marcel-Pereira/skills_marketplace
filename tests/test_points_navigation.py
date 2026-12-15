"""Both dashboard modes show usable points outside the navigation."""

import re

import pytest

from app import db
from app.models import User


@pytest.mark.parametrize(
    "mode,points,reserved,expected",
    [
        ("learner", 3, 0, "3 points available"),
        ("learner", 3, 1, "2 points available · 1 reserved"),
        ("learner", 3, 2, "1 point available · 2 reserved"),
        ("learner", 3, 3, "0 points available · 3 reserved"),
        ("learner", 0, 0, "0 points available"),
        ("sharer", 3, 1, "2 points available · 1 reserved"),
        ("both", 3, 1, "2 points available · 1 reserved"),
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
    link = re.search(
        r'<a\b[^>]*class="points-balance"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
        page,
        re.DOTALL,
    )
    assert link is not None
    assert " ".join(link.group(2).split()) == expected
    assert link.group(1) == "/lessons"
    details = authenticated_client.get(link.group(1))
    assert details.status_code == 200
