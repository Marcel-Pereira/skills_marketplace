"""A new account saves both sets of skills before reaching the dashboard."""

from app.models import Listing, User


def test_signup_continues_through_onboarding_and_saves_both_skill_lists(
    client, app, catalog, user_data
):
    response = client.post("/signup", data=user_data)
    assert response.status_code == 302
    assert response.headers["Location"] == "/onboarding/learn"

    response = client.post("/onboarding/learn", data={"learns": ["Spanish", "Guitar", "Cooking"]})
    assert response.status_code == 302
    assert response.headers["Location"] == "/onboarding/teach"

    response = client.post("/onboarding/teach", data={"teaches": ["Python", "Statistics", "Marketing"]})
    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"

    with app.app_context():
        user = User.query.filter_by(username=user_data["username"]).one()
        assert {
            kind: {listing.skill.name for listing in Listing.query.filter_by(
                user_id=user.id, type=kind, is_active=True
            )}
            for kind in ("learn", "teach")
        } == {
            "learn": {"Spanish", "Guitar", "Cooking"},
            "teach": {"Python", "Statistics", "Marketing"},
        }
