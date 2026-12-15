"""Editing skill choices preserves listing data and respects account boundaries."""

import re

import pytest

from app import db
from app.models import Listing, Skill, User


CHOICES = {
    "learns": ["Spanish", "Guitar", "Cooking"],
    "teaches": ["Spanish", "Python", "Chess"],
}


@pytest.fixture
def listing_accounts(app, catalog, user_id):
    """Save two users' skill listings and return their IDs for the isolation tests."""
    with app.app_context():
        observer = User(username="observer", email="observer@example.test", password_hash="unused")
        db.session.add(observer)
        db.session.flush()
        other_id = observer.id
        skills = {skill.name: skill.id for skill in Skill.query.all()}
        for person_id, choices in (
            (user_id, CHOICES),
            (other_id, {"learns": ["Spanish", "French"], "teaches": ["Spanish", "Java"]}),
        ):
            for listing_type, field in (("learn", "learns"), ("teach", "teaches")):
                for name in choices[field]:
                    db.session.add(Listing(
                        user_id=person_id, skill_id=skills[name], type=listing_type,
                        level="advanced", description=f"{person_id}'s {name} details",
                    ))
        db.session.commit()
        return {"mine": user_id, "other": other_id}


def spanish_listing(app, user_id, listing_type):
    with app.app_context():
        spanish = Skill.query.filter_by(name="Spanish").one()
        # one() also guards against creating duplicate listings on restoration.
        listing = Listing.query.filter_by(
            user_id=user_id, skill_id=spanish.id, type=listing_type
        ).one()
        return (listing.id, listing.is_active, listing.level, listing.description, listing.created_at)


@pytest.mark.parametrize("listing_type, field", [("learn", "learns"), ("teach", "teaches")])
@pytest.mark.parametrize("screen", ["profile", "onboarding"])
def test_removed_skill_can_be_restored_with_its_original_details(
    app, authenticated_client, listing_accounts, listing_type, field, screen
):
    before = spanish_listing(app, listing_accounts["mine"], listing_type)
    path = "/profile" if screen == "profile" else f"/onboarding/{listing_type}"
    without_spanish = {**CHOICES, field: ["Piano", *CHOICES[field][1:]]}

    assert authenticated_client.post(path, data=without_spanish).status_code == 302
    assert spanish_listing(app, listing_accounts["mine"], listing_type) == (
        before[0], False, *before[2:]
    )
    page = authenticated_client.get("/profile?tab=skills").get_data(as_text=True)
    assert not re.search(fr'name="{field}" value="Spanish"\s+checked', page)

    assert authenticated_client.post(path, data=CHOICES).status_code == 302
    assert spanish_listing(app, listing_accounts["mine"], listing_type) == before
    page = authenticated_client.get("/profile?tab=skills").get_data(as_text=True)
    assert re.search(fr'name="{field}" value="Spanish"\s+checked', page)


@pytest.mark.parametrize("listing_type, field, opposite", [
    ("learn", "learns", "teach"),
    ("teach", "teaches", "learn"),
])
def test_onboarding_changes_only_the_selected_direction(
    app, authenticated_client, listing_accounts, listing_type, field, opposite
):
    before = spanish_listing(app, listing_accounts["mine"], opposite)

    response = authenticated_client.post(
        f"/onboarding/{listing_type}", data={field: ["Piano", *CHOICES[field][1:]]}
    )

    assert response.status_code == 302
    assert not spanish_listing(app, listing_accounts["mine"], listing_type)[1]
    assert spanish_listing(app, listing_accounts["mine"], opposite) == before


def test_profile_skill_changes_do_not_change_another_accounts_listings(
    app, authenticated_client, listing_accounts
):
    before = {
        kind: spanish_listing(app, listing_accounts["other"], kind)
        for kind in ("learn", "teach")
    }

    response = authenticated_client.post("/profile", data={
        field: ["Piano", *choices[1:]] for field, choices in CHOICES.items()
    })

    assert response.status_code == 302
    assert {
        kind: spanish_listing(app, listing_accounts["other"], kind)
        for kind in ("learn", "teach")
    } == before


def test_profile_preselects_only_the_signed_in_accounts_skills(authenticated_client, listing_accounts):
    page = authenticated_client.get("/profile?tab=skills").get_data(as_text=True)

    for field, selected, other in (("learns", "Guitar", "French"), ("teaches", "Python", "Java")):
        assert re.search(fr'name="{field}" value="{selected}"\s+checked', page)
        assert not re.search(fr'name="{field}" value="{other}"\s+checked', page)
