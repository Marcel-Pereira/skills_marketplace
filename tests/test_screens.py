import re
import pytest

from app.sample_data import PEOPLE

@pytest.fixture
def matching_data(app, catalog, authenticated_client, user_id):
    """Create real database users and listings for dashboard tests."""

    from app import db
    from app.models import User, Skill, Listing

    # Give the signed-in user skills to match against.
    authenticated_client.post(
        "/profile",
        data={
            "learns": ["Spanish", "Guitar", "Graphic Design"],
            # Chess makes the required 3; none of the example people want to learn it.
            "teaches": ["Python", "Statistics", "Chess"],
        },
    )

    with app.app_context():
        # Reuse the familiar example people, but save them in the database.
        for person in PEOPLE:
            user = User(
                email=f"{person['name'].lower()}@example.com",
                username=person["name"],
            )
            user.set_password("test-password")
            db.session.add(user)
            db.session.flush()

            for listing_type, field in [
                ("teach", "teaches"),
                ("learn", "learns"),
            ]:
                for skill_name in person[field]:
                    # Every example skill is in the catalog loaded by the catalog fixture.
                    skill = Skill.query.filter_by(name=skill_name).first()

                    db.session.add(
                        Listing(
                            user_id=user.id,
                            skill_id=skill.id,
                            type=listing_type,
                            is_active=True,
                        )
                    )

        db.session.commit()


@pytest.mark.parametrize("path", ["/signup", "/login"])
def test_public_screens_load(client, path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("path", ["/onboarding/learn", "/onboarding/teach",
                                  "/dashboard", "/dashboard?mode=sharer"])
def test_protected_screens_load(authenticated_client, path):
    assert authenticated_client.get(path).status_code == 200


def test_signup_flow_goes_through_onboarding_to_dashboard(client, catalog, user_data):
    signup = client.post("/signup", data=user_data)
    assert signup.status_code == 302
    assert signup.headers["Location"] == "/onboarding/learn"

    learn = client.post("/onboarding/learn", data={"learns": ["Spanish", "Guitar", "Cooking"]})
    assert learn.status_code == 302
    assert learn.headers["Location"] == "/onboarding/teach"

    teach = client.post("/onboarding/teach", data={"teaches": ["Python", "Statistics", "Marketing"]})
    assert teach.status_code == 302
    assert teach.headers["Location"] == "/dashboard"
    assert client.get("/dashboard").status_code == 200


def test_learner_shows_only_matching_people(authenticated_client, matching_data):
    # The sample user wants to learn Spanish, Guitar, and Design.
    # Mateo and Jiwoo teach matching skills, but Sam does not.
    page = authenticated_client.get(
        "/dashboard?mode=learner&filter=profile"
    ).data

    assert b"Mateo" in page
    assert b"Jiwoo" in page
    assert b"Sam" not in page

    # People with more matching skills should appear first.
    assert page.index(b"Mateo") < page.index(b"Jiwoo")

def test_sharer_shows_only_matching_people(authenticated_client, matching_data):
    # The sample user teaches Python and Statistics.
    # Only people who want to learn those skills should appear.
    page = authenticated_client.get(
        "/dashboard?mode=sharer&filter=profile"
    ).data

    # These people want to learn skills the user can teach.
    assert b"Mateo" in page
    assert b"Sam" in page

    # These people do not want to learn the user's teaching skills.
    assert b"Linh" not in page
    assert b"Jiwoo" not in page


def test_learner_skill_filter_shows_people_who_teach_it(authenticated_client, matching_data):
    page = authenticated_client.get("/dashboard?mode=learner&skill=Spanish").data
    assert b"Mateo" in page
    assert b"Linh" not in page  # Linh wants to learn Spanish, doesn't teach it


def test_single_skill_filter_shows_only_relevant_people(
    authenticated_client, matching_data
):
    """A single skill filter shows only matching people for that skill."""

    # Mateo teaches Spanish, while Jiwoo teaches Design.
    spanish_page = authenticated_client.get(
        "/dashboard?mode=learner&filter=skill&skill=Spanish"
    ).data

    assert b"Mateo" in spanish_page
    assert b"Jiwoo" not in spanish_page

    # Selecting Design should show Jiwoo instead of Mateo.
    design_page = authenticated_client.get(
        "/dashboard?mode=learner&filter=skill&skill=Graphic+Design"
    ).data

    assert b"Jiwoo" in design_page
    assert b"Mateo" not in design_page


def test_sharer_skill_filter_shows_people_who_want_to_learn_it(
    authenticated_client, matching_data
):
    """By Skill shows people requesting the chosen skill, regardless of profile."""
    python_page = authenticated_client.get(
        "/dashboard?mode=sharer&filter=skill&skill=Python"
    ).data
    assert b"Mateo" in python_page
    assert b"Linh" not in python_page

    spanish_page = authenticated_client.get(
        "/dashboard?mode=sharer&filter=skill&skill=Spanish"
    ).data
    assert b"Linh" in spanish_page
    assert b"Mateo" not in spanish_page

def test_skill_filter_shows_selected_skills(authenticated_client, catalog):
    """The By Skill filter should keep selected skills checked."""

    # Open the dashboard with Spanish selected.
    response = authenticated_client.get(
        "/dashboard?mode=learner&filter=skill&skill=Spanish"
    )

    assert response.status_code == 200

    page = response.data.decode()

    # The selected skill should appear in the dropdown.
    assert 'value="Spanish"' in page
    assert "checked" in page

    # The By Skill form keeps the primary filter (Everyone) while skills are picked.
    assert 'name="filter" value="default"' in page

    # The user should be able to switch back to Everyone or My Profile.
    assert "Everyone" in page
    assert "My Profile" in page


def test_logo_links_to_dashboard_when_signed_in(client):
    assert b'<a class="brand" href="/dashboard">Skills Marketplace</a>' in client.get("/dashboard").data
    assert b'<a class="brand" href="/">Skills Marketplace</a>' in client.get("/signin").data


def test_profile_preselects_my_skills(authenticated_client, catalog):
    """The profile shows skills saved for the signed-in user."""

    # Save skills through onboarding.
    authenticated_client.post(
        "/onboarding/learn",
        data={"learns": ["Spanish", "Guitar", "Cooking"]}
    )

    authenticated_client.post(
        "/onboarding/teach",
        data={"teaches": ["Python", "Statistics", "Marketing"]}
    )

    page = authenticated_client.get("/profile?tab=skills").data.decode()

    assert 'value="Spanish" checked' in page
    assert 'value="Guitar" checked' in page
    assert 'value="Python" checked' in page
    assert 'value="JavaScript" checked' not in page


def test_profile_save_and_filter(authenticated_client, app, user_id, catalog):
    """Profile changes are saved in the database and used for filtering."""

    from app.models import Listing

    # Change the user's skills through the profile page.
    response = authenticated_client.post(
        "/profile",
        data={
            "learns": ["Cooking", "Piano", "Photography"],
            "teaches": ["Python", "Statistics", "Marketing"],
            "then": "filter",
        }
    )

    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard?mode=learner&filter=profile"

    # Verify the changes were saved for the correct account.
    with app.app_context():
        listings = Listing.query.filter_by(user_id=user_id).all()

        learning_skills = {
            listing.skill.name
            for listing in listings
            if listing.type == "learn"
        }

        teaching_skills = {
            listing.skill.name
            for listing in listings
            if listing.type == "teach"
        }

        assert learning_skills == {"Cooking", "Piano", "Photography"}
        assert teaching_skills == {"Python", "Statistics", "Marketing"}

    # The profile should display the newly saved selections.
    page = authenticated_client.get("/profile?tab=skills").data.decode()

    assert 'value="Cooking" checked' in page
    assert 'value="Python" checked' in page
    assert 'value="Spanish" checked' not in page

def test_connect_opens_chat_and_sending_adds_message(authenticated_client, matching_data):
    # Mateo matches the sample user's learning interests,
    # so their Connect button should appear on the dashboard.
    dashboard = authenticated_client.get("/dashboard").data
    assert b"/chat/Mateo" in dashboard

    # Wei does not match the current learner profile,
    # but an existing chat route should still work.
    response = authenticated_client.post(
        "/chat/Wei",
        data={"text": "Hi Wei, can you teach me Mandarin?"}
    )

    assert response.headers["Location"] == "/chat/Wei"
    assert b"can you teach me Mandarin?" in authenticated_client.get("/chat/Wei").data
    assert b"Wei" in authenticated_client.get("/messages").data


def test_chat_with_unknown_person_is_404(authenticated_client):
    assert authenticated_client.get("/chat/Nobody").status_code == 404

def test_logo_links_to_dashboard_when_signed_in(authenticated_client):
    assert b'<a class="brand" href="/dashboard">Skills Marketplace</a>' in authenticated_client.get("/dashboard").data


def test_logo_links_home_on_login_page(client):
    assert b'<a class="brand" href="/">Skills Marketplace</a>' in client.get("/login").data

def test_onboarding_saves_skills_to_database(authenticated_client, app, user_id, catalog):
    """Check that onboarding saves learning and teaching skills for the user."""

    from app.models import Listing

    # Save the skills the user wants to learn.
    response = authenticated_client.post(
        "/onboarding/learn",
        data={"learns": ["Spanish", "Guitar", "Cooking"]}
    )

    assert response.status_code == 302
    assert response.headers["Location"] == "/onboarding/teach"

    # Save the skills the user can teach.
    response = authenticated_client.post(
        "/onboarding/teach",
        data={"teaches": ["Python", "Statistics", "Marketing"]}
    )

    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"

    # Verify that the selected skills were actually saved in the database.
    with app.app_context():
        listings = Listing.query.filter_by(user_id=user_id).all()

        learning_skills = {
            listing.skill.name
            for listing in listings
            if listing.type == "learn"
        }

        teaching_skills = {
            listing.skill.name
            for listing in listings
            if listing.type == "teach"
        }

        assert learning_skills == {"Spanish", "Guitar", "Cooking"}
        assert teaching_skills == {"Python", "Statistics", "Marketing"}

def test_users_have_separate_skill_profiles(app, client, user_id, catalog):
    """Changing one user's skills must not change another user's profile."""

    from app import db
    from app.models import User

    # Log in as the first user and save their learning skills.
    response = client.post(
        "/login",
        data={
            "username": "test@example.com",
            "password": "secret-password"
        }
    )
    assert response.status_code == 302

    client.post(
        "/profile",
        data={
            "learns": ["Spanish", "French", "German"],
            "teaches": ["Python", "Java", "SQL"]
        }
    )

    # Create a second user in the database.
    with app.app_context():
        second_user = User(
            email="second@example.com",
            username="second-user"
        )
        second_user.set_password("second-password")

        db.session.add(second_user)
        db.session.commit()

    # Log out of the first account.
    client.post("/logout")

    # Log in as the second user.
    response = client.post(
        "/login",
        data={
            "username": "second@example.com",
            "password": "second-password"
        }
    )
    assert response.status_code == 302

    # The second user's profile should not contain the first user's skills.
    page = client.get("/profile?tab=skills").data.decode()

    assert 'value="Spanish" checked' not in page
    assert 'value="Python" checked' not in page

    # The second user can save different skills.
    client.post(
        "/profile",
        data={
            "learns": ["Guitar", "Piano", "Drawing"],
            "teaches": ["Statistics", "Calculus", "Chess"]
        }
    )

    page = client.get("/profile?tab=skills").data.decode()

    assert 'value="Guitar" checked' in page
    assert 'value="Statistics" checked' in page

    # Return to the first user and check their skills are unchanged.
    client.post("/logout")

    client.post(
        "/login",
        data={
            "username": "test@example.com",
            "password": "secret-password"
        }
    )

    page = client.get("/profile?tab=skills").data.decode()

    assert 'value="Spanish" checked' in page
    assert 'value="Python" checked' in page
    assert 'value="Guitar" checked' not in page

def test_dashboard_matches_real_users(app, authenticated_client, user_id, catalog):
    """Show matching database users, not unrelated sample people."""

    from app import db
    from app.models import User, Skill, Listing

    with app.app_context():
        # Create two other users.
        teacher = User(
            email="teacher@example.com",
            username="real-spanish-teacher"
        )
        teacher.set_password("password123")

        unrelated = User(
            email="unrelated@example.com",
            username="real-java-teacher"
        )
        unrelated.set_password("password123")

        db.session.add_all([teacher, unrelated])
        db.session.flush()

        # The skills they teach come from the catalog.
        spanish = Skill.query.filter_by(name="Spanish").first()
        java = Skill.query.filter_by(name="Java").first()

        db.session.add_all([
            Listing(
                user_id=teacher.id,
                skill_id=spanish.id,
                type="teach"
            ),
            Listing(
                user_id=unrelated.id,
                skill_id=java.id,
                type="teach"
            )
        ])

        db.session.commit()

    # The signed-in user wants to learn Spanish (plus two skills nobody here teaches).
    authenticated_client.post(
        "/profile",
        data={"learns": ["Spanish", "French", "German"],
              "teaches": ["Python", "Statistics", "Marketing"]}
    )

    # Check the Learner dashboard using personalized matching.
    page = authenticated_client.get(
        "/dashboard?mode=learner&filter=profile"
    ).data

    # Show the real user teaching Spanish.
    assert b"real-spanish-teacher" in page

    # Hide the unrelated user.
    assert b"real-java-teacher" not in page

    # Do not show the signed-in user as their own match.
    assert b"test-user" not in page

def test_single_skill_filter_matches_correct_people(
    authenticated_client, matching_data
):
    """A selected skill should show only people matching that skill."""

    # Mateo teaches Spanish and Guitar.
    # Jiwoo teaches Design.
    # Selecting Spanish should show Mateo, but not Jiwoo.
    page = authenticated_client.get(
        "/dashboard?mode=learner&filter=skill&skill=Spanish"
    ).data

    assert b"Mateo" in page
    assert b"Jiwoo" not in page
    assert b"Sam" not in page

    # Switching to Design should show Jiwoo instead.
    page = authenticated_client.get(
        "/dashboard?mode=learner&filter=skill&skill=Graphic+Design"
    ).data

    assert b"Jiwoo" in page
    assert b"Mateo" not in page

def test_sharer_single_skill_filter(
    authenticated_client, matching_data
):
    """Show only people who want to learn the selected skill."""

    # Mateo wants to learn Python.
    # Sam wants to learn Statistics.

    # Selecting Python should show Mateo, but not Sam.
    page = authenticated_client.get(
        "/dashboard?mode=sharer&filter=skill&skill=Python"
    ).data

    assert b"Mateo" in page
    assert b"Sam" not in page

    # Selecting Statistics should show Sam, but not Mateo.
    page = authenticated_client.get(
        "/dashboard?mode=sharer&filter=skill&skill=Statistics"
    ).data

    assert b"Sam" in page
    assert b"Mateo" not in page

def test_by_skill_works_independently_of_profile(
    authenticated_client, matching_data
):
    """With Everyone, picking Mandarin Chinese finds its teachers even though it isn't in my profile."""
    page = authenticated_client.get(
        "/dashboard?mode=learner&filter=default&skill=Mandarin+Chinese"
    ).data
    # Check the names on the cards: plain b"Wei" would also match "Weightlifting" in the list.
    assert b"<h3>Wei</h3>" in page
    assert b"<h3>Mateo</h3>" not in page

def test_inactive_skill_listing_is_not_a_match(
    app, authenticated_client, matching_data
):
    """Inactive teaching listings must not produce learner matches."""

    from app import db
    from app.models import Listing, User, Skill

    with app.app_context():
        # Find Mateo's Spanish teaching listing.
        mateo = User.query.filter_by(username="Mateo").first()
        spanish = Skill.query.filter_by(name="Spanish").first()

        listing = Listing.query.filter_by(
            user_id=mateo.id,
            skill_id=spanish.id,
            type="teach"
        ).first()

        # Disable only the Spanish listing.
        listing.is_active = False
        db.session.commit()

    # Mateo still teaches Guitar, so he can appear for Guitar.
    guitar_page = authenticated_client.get(
        "/dashboard?mode=learner&filter=skill&skill=Guitar"
    ).data

    assert b"Mateo" in guitar_page

    # Mateo should not appear for Spanish anymore.
    spanish_page = authenticated_client.get(
        "/dashboard?mode=learner&filter=skill&skill=Spanish"
    ).data

    assert b"Mateo" not in spanish_page


def test_empty_profile_shows_no_matches(
    app, authenticated_client, matching_data, user_id
):
    """A user with no saved skills should have no personalized matches."""

    from app import db
    from app.models import Listing

    # The profile page refuses fewer than 3 skills, so an empty profile is
    # set up by removing the user's saved skills directly.
    with app.app_context():
        Listing.query.filter_by(user_id=user_id).delete()
        db.session.commit()

    # Neither Learner nor Sharer should show unrelated people.
    for mode in ("learner", "sharer"):
        page = authenticated_client.get(
            f"/dashboard?mode={mode}&filter=profile"
        )

        assert page.status_code == 200
        assert b"No one matches these skills yet" in page.data

        # Existing sample people should not appear as matches.
        assert b"Mateo" not in page.data
        assert b"Jiwoo" not in page.data
        assert b"Sam" not in page.data

def test_default_and_profile_have_distinct_results(
    authenticated_client, matching_data
):
    """Default shows everyone; My Profile only shows matching teachers."""
    default_page = authenticated_client.get(
        "/dashboard?mode=learner&filter=default"
    ).data
    profile_page = authenticated_client.get(
        "/dashboard?mode=learner&filter=profile"
    ).data

    assert b"Mateo" in default_page
    assert b"Jiwoo" in default_page
    assert b"Wei" in default_page
    assert b"Sam" in default_page

    assert b"Mateo" in profile_page
    assert b"Jiwoo" in profile_page
    assert b"<h3>Wei</h3>" not in profile_page  # plain "Wei" also matches "Weightlifting"
    assert b"Sam" not in profile_page


def test_multiple_skill_filters(authenticated_client, matching_data):
    """Show people matching at least one selected skill."""
    page = authenticated_client.get(
        "/dashboard?mode=learner&filter=skill&skill=Spanish&skill=Graphic+Design"
    ).data

    assert b"Mateo" in page
    assert b"Jiwoo" in page
    assert b"Sam" not in page


def test_removing_one_skill_keeps_other_filters(
    authenticated_client, matching_data
):
    """Removing Spanish should keep Graphic Design selected."""
    page = authenticated_client.get(
        "/dashboard?mode=learner&filter=skill"
        "&skill=Spanish&skill=Graphic+Design&remove_skill=Spanish"
    ).data

    assert b"Jiwoo" in page
    assert b"Mateo" not in page
    assert b'value="Graphic Design"' in page
    assert b"checked" in page


def test_profile_save_preserves_listing_details(
    authenticated_client, app, user_id, catalog
):
    """Saving unchanged skills must preserve listing details and IDs."""
    from app import db
    from app.models import Listing, Skill

    authenticated_client.post(
        "/profile",
        data={"learns": ["Spanish", "Guitar", "Cooking"],
              "teaches": ["Python", "Statistics", "Marketing"]}
    )

    with app.app_context():
        spanish = Skill.query.filter_by(name="Spanish").first()
        listing = Listing.query.filter_by(
            user_id=user_id, type="learn", skill_id=spanish.id
        ).first()

        original_id = listing.id
        listing.level = "advanced"
        listing.description = "I want to practice conversation."
        db.session.commit()

    authenticated_client.post(
        "/profile",
        data={"learns": ["Spanish", "Guitar", "Cooking"],
              "teaches": ["Python", "Statistics", "Marketing"]}
    )

    with app.app_context():
        spanish = Skill.query.filter_by(name="Spanish").first()
        listing = Listing.query.filter_by(
            user_id=user_id, type="learn", skill_id=spanish.id
        ).first()

        assert listing.id == original_id
        assert listing.level == "advanced"
        assert listing.description == "I want to practice conversation."


def test_skill_filter_applies_instantly_and_shows_picked_skills_as_chips(authenticated_client, matching_data):
    """Ticking a skill submits the filter right away, and picked skills are small removable chips."""
    page = authenticated_client.get(
        "/dashboard?mode=learner&filter=skill&skill=Spanish"
    ).data.decode()

    assert 'onchange="this.submit()"' in page
    assert ">Apply<" not in page
    assert 'class="chip remove-chip"' in page and 'value="Spanish"' in page


def test_by_skill_narrows_my_profile_and_keeps_it_selected(authenticated_client, matching_data):
    """By Skill is a second filter: with My Profile on, it lists only my skills and narrows my matches."""
    # My learning skills are Spanish, Guitar and Graphic Design (see matching_data).
    page = authenticated_client.get("/dashboard?mode=learner&filter=profile").data.decode()
    assert 'value="Spanish"' in page and 'value="Graphic Design"' in page
    assert 'value="Python"' not in page  # not one of my learning skills, so not offered

    page = authenticated_client.get(
        "/dashboard?mode=learner&filter=profile&skill=Graphic+Design"
    ).data.decode()
    assert "<h3>Jiwoo</h3>" in page        # teaches Graphic Design
    assert "<h3>Mateo</h3>" not in page    # matches my profile, but not the picked skill
    assert 'name="filter" value="profile"' in page
    # My Profile stays the highlighted (dark) button while a skill is picked
    assert re.search(r'class="button"\s+href="/dashboard\?mode=learner&amp;filter=profile"', page)


@pytest.mark.parametrize("listing_type", ["learn", "teach"])
@pytest.mark.parametrize("screen", ["profile", "onboarding"])
def test_removed_skills_restore_details_without_changing_other_listings(
    app, authenticated_client, user_id, user_data, catalog, listing_type, screen
):
    from app import db
    from app.models import Listing, Skill, User

    choices = {"learns": ["Spanish", "Guitar", "Cooking"],
               "teaches": ["Spanish", "Python", "Chess"]}
    assert authenticated_client.post("/profile", data=choices).status_code == 302
    field = {"learn": "learns", "teach": "teaches"}[listing_type]
    path = "/profile" if screen == "profile" else f"/onboarding/{listing_type}"
    other_type = "teach" if listing_type == "learn" else "learn"

    with app.app_context():
        spanish = Skill.query.filter_by(name="Spanish").one()
        listing = Listing.query.filter_by(
            user_id=user_id, type=listing_type, skill_id=spanish.id
        ).one()
        listing.level = "advanced"
        listing.description = "Keep my conversation lesson details."
        other_person = User(username="skill-observer", email="observer@example.test")
        other_person.set_password("observer-password")
        db.session.add(other_person)
        db.session.flush()
        other_listing = Listing(user_id=other_person.id, skill_id=spanish.id,
                                type=listing_type, description="Another person's details")
        db.session.add(other_listing)
        db.session.commit()
        original_id = listing.id
        created_at = listing.created_at
        other_listing_id = other_listing.id
        opposite_id = Listing.query.filter_by(
            user_id=user_id, type=other_type, skill_id=spanish.id
        ).one().id

    observer = app.test_client()
    assert observer.post("/login", data={
        "username": "skill-observer", "password": "observer-password"
    }).status_code == 302
    mode = "learner" if listing_type == "teach" else "sharer"
    dashboard = f"/dashboard?mode={mode}&filter=default&skill=Spanish"
    account_card = f"<h3>{user_data['username']}</h3>"

    for selected in (["Piano", *choices[field][1:]], choices[field]):
        posted = {**choices, field: selected}
        assert authenticated_client.post(path, data=posted).status_code == 302
        active = "Spanish" in selected
        with app.app_context():
            listing = db.session.get(Listing, original_id)
            assert listing is not None
            assert listing.is_active == active
            assert (listing.level, listing.description, listing.created_at) == (
                "advanced", "Keep my conversation lesson details.", created_at
            )
            assert Listing.query.filter_by(
                user_id=user_id, skill_id=listing.skill_id, type=listing_type
            ).count() == 1
            assert db.session.get(Listing, opposite_id).is_active
            other_listing = db.session.get(Listing, other_listing_id)
            assert other_listing.is_active
            assert other_listing.description == "Another person's details"
        page = authenticated_client.get("/profile?tab=skills").get_data(as_text=True)
        assert (f'name="{field}" value="Spanish" checked' in page) == active
        assert (account_card in observer.get(dashboard).get_data(as_text=True)) == active


def test_signed_in_user_opening_signup_goes_to_dashboard(authenticated_client):
    response = authenticated_client.get("/signup")
    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"
