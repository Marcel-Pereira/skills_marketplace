"""The listing helper validates raw choices independently of HTTP form validation."""
from app import db
from app.models import Category, Listing, Skill, User
from app.routes import save_user_skills


def test_only_normalized_distinct_catalog_skills_become_listings(app, user_id):
    with app.app_context():
        db.session.add(Skill(name="Known", category=Category(name="Test category")))
        db.session.commit()
        user = db.session.get(User, user_id)

        save_user_skills(user, "learn", [
            " Known ", "Known", None, "", "  ", "x" * 101, "Unknown",
        ])

        listings = Listing.query.filter_by(user_id=user_id, type="learn").all()
        assert [listing.skill.name for listing in listings] == ["Known"]
        assert listings[0].is_active
