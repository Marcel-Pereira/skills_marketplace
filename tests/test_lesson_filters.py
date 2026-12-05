"""Status filters keep lessons private and preserve the selected view after actions."""

from datetime import timedelta
import re
from uuid import uuid4

import pytest

from app import db
from app.models import Lesson, User
from lesson_helpers import now, post_form, requested_lesson


@pytest.fixture
def mixed_lessons(app, people):
    """Each status has a lesson in each of my roles and one between other accounts."""
    own_ids = {}
    with app.app_context():
        for status in ("requested", "scheduled", "completed", "cancelled"):
            own_ids[status] = []
            for learner, teacher in (
                (people["learner"], people["teacher"]),
                (people["outsider"], people["learner"]),
                (people["teacher"], people["outsider"]),
            ):
                lesson = Lesson(
                    learner_id=learner, teacher_id=teacher, requested_by_id=teacher,
                    skill_id=people["skill"], status=status, booking_key=str(uuid4()),
                    scheduled_at=now() + timedelta(hours=-1 if status == "completed" else 24),
                )
                if status in ("scheduled", "completed"):
                    lesson.accepted_at = now() - timedelta(days=1)
                if status == "completed":
                    lesson.teacher_confirmed_at = lesson.learner_confirmed_at = now()
                    lesson.completed_at = now()
                db.session.add(lesson)
                db.session.flush()
                if people["learner"] in (learner, teacher):
                    own_ids[status].append(lesson.id)
        for user in User.query.all():
            user.reserved_points = 1
        db.session.commit()
    return own_ids


def lesson_ids(page):
    return [int(value) for value in re.findall(r'aria-labelledby="lesson-(\d+)"', page)]


def active_filter(page):
    return re.findall(r'aria-current="page">([^<]+)</a>', page)


@pytest.mark.parametrize("status,label", [
    ("requested", "Requests"), ("scheduled", "Scheduled"),
    ("completed", "Completed"), ("cancelled", "Cancelled"),
])
def test_filter_includes_both_roles_and_excludes_other_accounts(
    authenticated_client, mixed_lessons, status, label
):
    response = authenticated_client.get(f"/lessons?status={status}")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    # Equal lesson times retain the existing descending id order.
    assert lesson_ids(page) == list(reversed(mixed_lessons[status]))
    assert active_filter(page) == [label]
    assert "Balance" in page and "Reserved for lessons" in page and "Available to use" in page


@pytest.mark.parametrize("query", ["", "?status=all", "?status=unknown"])
def test_default_and_invalid_filter_show_all_own_lessons(
    authenticated_client, mixed_lessons, query
):
    response = authenticated_client.get(f"/lessons{query}")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert set(lesson_ids(page)) == {item for ids in mixed_lessons.values() for item in ids}
    assert active_filter(page) == ["All"]


def test_empty_filter_offers_return_to_all_lessons(app, authenticated_client, people):
    lesson_id = requested_lesson(app, authenticated_client, people)
    page = authenticated_client.get("/lessons?status=completed").get_data(as_text=True)
    assert lesson_ids(page) == []
    assert "No lessons match this filter." in page
    assert '<a href="/lessons">View all lessons</a>' in page
    assert "You have no lessons yet." not in page
    assert lesson_ids(authenticated_client.get("/lessons").get_data(as_text=True)) == [lesson_id]


def test_accept_returns_to_requests_without_the_accepted_lesson(
    authenticated_client, mixed_lessons
):
    path = "/lessons?status=requested"
    page = authenticated_client.get(path).get_data(as_text=True)
    assert f'name="next" value="{path}"' in page
    accepted_id = mixed_lessons["requested"][0]
    response = post_form(
        authenticated_client, f"/lessons/{accepted_id}/accept", {"next": path}
    )
    assert response.status_code == 302
    assert response.headers["Location"] == path
    page = authenticated_client.get(response.headers["Location"]).get_data(as_text=True)
    assert active_filter(page) == ["Requests"]
    assert lesson_ids(page) == [mixed_lessons["requested"][1]]
    scheduled_page = authenticated_client.get("/lessons?status=scheduled").get_data(as_text=True)
    assert accepted_id in lesson_ids(scheduled_page)


def test_status_filter_requires_login(client):
    response = client.get("/lessons?status=completed")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]
