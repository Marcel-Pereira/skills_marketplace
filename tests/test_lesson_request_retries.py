"""Old request forms describe the saved lesson instead of claiming a new request."""
from datetime import timedelta
from uuid import uuid4

import pytest

from app import db
from app.models import Lesson
from lesson_helpers import balances, now, only_lesson_id, post_form, signed_in_client


@pytest.mark.parametrize("outcome, expected_status, expected_message", [
    ("requested", "requested", "Your request was sent to points-teacher."),
    ("accepted", "scheduled", "This lesson has already been accepted."),
    ("completed", "completed", "This lesson is already completed."),
    ("withdrawn", "cancelled", "This lesson was cancelled."),
    ("declined", "cancelled", "This lesson was cancelled."),
    ("cancelled_after_acceptance", "cancelled", "This lesson was cancelled."),
])
def test_retry_describes_current_state_without_changing_the_lesson(
    app, authenticated_client, people, monkeypatch,
    outcome, expected_status, expected_message,
):
    teacher = signed_in_client(app, "points-teacher")
    scheduled_at = now() + timedelta(days=1)
    form = {
        "option": f"learn:{people['skill']}",
        "scheduled_at": scheduled_at.strftime("%Y-%m-%dT%H:%M"),
        "booking_key": str(uuid4()),
    }
    path = f"/lessons/request/{people['teacher']}"
    assert post_form(authenticated_client, path, form).status_code == 302
    lesson_id = only_lesson_id(app)

    if outcome in ("accepted", "completed", "cancelled_after_acceptance"):
        assert post_form(teacher, f"/lessons/{lesson_id}/accept").status_code == 302
    if outcome == "completed":
        # Advance the clock, keeping the original form and stored time identical.
        monkeypatch.setattr("app.lessons.now_utc", lambda: scheduled_at + timedelta(hours=1))
        for client in (authenticated_client, teacher):
            assert post_form(client, f"/lessons/{lesson_id}/confirm").status_code == 302
    elif outcome in ("withdrawn", "declined", "cancelled_after_acceptance"):
        canceller = teacher if outcome == "declined" else authenticated_client
        assert post_form(canceller, f"/lessons/{lesson_id}/cancel").status_code == 302

    before = balances(app, people)
    # Consume prior flashes, so the assertion checks this retry's message only.
    authenticated_client.get("/lessons")
    response = post_form(authenticated_client, path, form, follow_redirects=True)
    page = response.get_data(as_text=True)
    assert response.status_code == 200
    assert expected_message in page
    if expected_status != "requested":
        assert "No new request was sent." in page
        assert "Your request was sent" not in page
        assert "They can accept or decline it in your chat." not in page
    with app.app_context():
        lesson = db.session.execute(db.select(Lesson)).scalar_one()
        assert lesson.id == lesson_id
        assert lesson.status == expected_status
        assert lesson.booking_key == form["booking_key"]
        assert lesson.scheduled_at.strftime("%Y-%m-%dT%H:%M") == form["scheduled_at"]
    assert balances(app, people) == before
