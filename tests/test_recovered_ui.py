"""Small UI pieces from the Dec 5 local preview that didn't make it into main."""
from app import db
from app.models import User


def add_carmen(app):
    with app.app_context():
        carmen = User(email="carmen@example.com", username="carmen", country_code="ES",
                      timezone="Europe/Madrid", bio="Graphic designer from Madrid.")
        carmen.set_password("secret-password")
        db.session.add(carmen)
        db.session.commit()


def test_dashboard_points_have_hover_rules(authenticated_client):
    page = authenticated_client.get("/dashboard").get_data(as_text=True)
    assert 'class="points-popup"' in page
    assert "Share a skill: you earn 1 point." in page
    assert "Learn a skill: you spend 1 point." in page


def test_lessons_page_shows_short_rules_with_links(authenticated_client):
    page = authenticated_client.get("/lessons").get_data(as_text=True)
    assert "Find someone to share with" in page
    assert "Find someone to learn from" in page
    assert "Either person can request a lesson" not in page


def test_chat_shows_country_local_time_and_bio(app, authenticated_client):
    add_carmen(app)
    page = authenticated_client.get("/chat/carmen").get_data(as_text=True)
    assert "Spain · " in page and "local time" in page
    assert "Graphic designer from Madrid." in page


def test_chat_without_profile_details_shows_just_the_name(app, authenticated_client):
    with app.app_context():
        other = User(email="plain@example.com", username="plain")
        other.set_password("secret-password")
        db.session.add(other)
        db.session.commit()
    page = authenticated_client.get("/chat/plain").get_data(as_text=True)
    assert 'class="person-meta"' not in page
    assert 'class="person-bio"' not in page
