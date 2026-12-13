from datetime import date
from urllib.parse import urlencode

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app import db
from app.lessons import lesson_events, lesson_only_chats, lesson_prompts
from app.messaging import get_conversation, list_conversations, send_message
from app.models import (
    MAX_MESSAGE_LENGTH, Category, Listing, SecurityQuestion, Skill, User, normalize_string,
)
from app.profile_forms import (
    COUNTRY_CODES, COUNTRY_OPTIONS, TIMEZONE_NAMES, TIMEZONE_OPTIONS,
    about_person, profile_account_values, profile_values,
    validate_profile_account, validate_profile_details,
)
from app.security import require_form_token
from app.skill_filters import skill_filter_groups

main = Blueprint("main", __name__)

def get_user_skills(user, listing_type):
    """Get the skills this user wants to learn or can teach."""

    listings = Listing.query.filter_by(
        user_id=user.id,
        type=listing_type,
        is_active=True
    ).all()

    return sorted(listing.skill.name for listing in listings)


def save_user_skills(user, listing_type, skill_names, commit=True):
    """Keep listing details when a skill is removed and later selected again."""

    names = list(dict.fromkeys(
        name.strip()
        for name in skill_names
        if name and name.strip() and len(name.strip()) <= 100
    ))

    existing = Listing.query.filter_by(
        user_id=user.id,
        type=listing_type
    ).all()

    # Include inactive listings so selecting them again restores their details.
    existing_by_name = {
        listing.skill.name: listing for listing in existing
    }

    # Inactive listings are hidden from profiles and dashboard matching.
    for name, listing in existing_by_name.items():
        listing.is_active = name in names

    # Add only newly selected skills.
    for name in names:
        if name in existing_by_name:
            continue

        # Skills come from the fixed catalog (see clean_selection), so none are created here.
        skill = Skill.query.filter_by(name=name).first()
        if skill is None:
            continue

        db.session.add(Listing(
            user_id=user.id,
            skill_id=skill.id,
            type=listing_type,
            is_active=True
        ))

    if commit:
        db.session.commit()


# Main user flow: sign up -> onboarding -> dashboard -> connect -> chat.
# Onboarding and profile skills are saved using the existing database models.
# The dashboard uses those saved skills to find matching users.


@main.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    return redirect(url_for("main.login"))


# --- Accounts ---

@main.route("/signup", methods=["GET", "POST"])
def signup():
    if current_user.is_authenticated:
        return redirect(url_for("main.onboarding_learn"))

    security_questions = SecurityQuestion.query.order_by(SecurityQuestion.id).all()

    def signup_page(status=200):
        return render_template("signup.html", security_questions=security_questions), status

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not email or not username or not password:
            flash("Email, username, and password are required.", "error")
            return signup_page(400)

        # Typing the password twice catches typos before the account is created.
        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return signup_page(400)

        question_id = request.form.get("security_question_id", type=int)
        question = db.session.get(SecurityQuestion, question_id) if question_id else None
        answer = request.form.get("security_answer", "")
        normalized_answer = normalize_string(answer)
        if question is None or not normalized_answer:
            flash("Choose a security question and enter an answer.", "error")
            return signup_page(400)
        if len(answer) > 255 or len(normalized_answer) > 255:
            flash("Security answers must be 255 characters or fewer.", "error")
            return signup_page(400)

        existing_user = User.query.filter(
            or_(User.email == email, User.username == username)
        ).first()
        if existing_user:
            flash("That email or username is already registered.", "error")
            return signup_page(409)

        user = User(email=email, username=username, security_question=question)
        user.set_password(password)
        user.set_security_answer(answer)
        db.session.add(user)

        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("That email or username is already registered.", "error")
            return signup_page(409)

        login_user(user)
        save_browser_timezone(user)
        return redirect(url_for("main.onboarding_learn"))

    return signup_page()


def save_browser_timezone(user):
    """Sign-up and login send the browser's timezone in a hidden field. If the person has
    none saved yet, keep it, so their lesson times show in local time from the start.
    A timezone they chose themselves is never replaced; they can change it in Profile."""
    detected = request.form.get("browser_timezone", "")
    if not user.timezone and detected in TIMEZONE_NAMES:
        user.timezone = detected
        db.session.commit()


@main.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        # One box accepts either the email or the username, since people often forget one.
        # Emails are saved in lowercase (see signup), so compare the email in lowercase too.
        login_name = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter(
            or_(User.email == login_name.lower(), User.username == login_name)
        ).first() if login_name else None

        if user is None or not user.check_password(password):
            return render_template(
                "login.html", login_error="Invalid email/username or password."
            ), 401

        login_user(user)
        save_browser_timezone(user)
        return redirect(url_for("main.dashboard"))

    return render_template("login.html")

@main.post("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("main.login"))

# --- Helper Functions ---
# Used in order to get skills and categories from the database to display in the onboarding and profile pages.


def get_categories():
    """The fixed catalog, for the pickers: every category with its skills."""
    # `selectinload`` eagerly loads each category's skills upfront.
    return (Category.query.options(selectinload(Category.skills))
            .order_by(Category.name).all())


def only_catalog_skills(names):
    """Keep only names that exist in the catalog, so a hand-made POST can't add skills."""
    if not names:
        return []
    rows = db.session.query(Skill.name).filter(Skill.name.in_(names)).all()
    known = {name for (name,) in rows}
    return [name for name in names if name in known]


# Every picker (onboarding steps, profile) needs at least this many skills.
MIN_SKILLS = 3


def clean_selection(names):
    """Keep only submitted skill names that exist in the catalog, removing duplicates and preserving order."""
    return list(dict.fromkeys(only_catalog_skills(names)))


def picked_skills(field, categories):
    """The skills picked in one picker. Closing an area deselects its skills: the picker sends
    {field}_shown together with the open areas, so skills in closed areas are dropped.
    (A form without {field}_shown, like a hand-made request, keeps every catalog skill sent.)"""
    chosen = clean_selection(request.form.getlist(field))
    if request.form.get(f"{field}_shown"):
        open_ids = set(request.form.getlist(f"{field}_areas"))
        area_of = {skill.name: str(category.id) for category in categories for skill in category.skills}
        chosen = [name for name in chosen if area_of.get(name) in open_ids]
    return chosen


def min_skills_error(skills, purpose):
    """Error message when fewer than MIN_SKILLS were picked, otherwise None.
    purpose finishes the sentence, e.g. "to learn" or "to share"."""
    if len(skills) >= MIN_SKILLS:
        return None
    return f"Pick at least {MIN_SKILLS} skills {purpose} (you picked {len(skills)})."


def search_skills(categories, query):
    """Skills whose name contains the text (any case), as (skill, category) pairs.
    It searches the categories already loaded for the picker, so it costs no extra query,
    and there is no LIKE pattern for the user to inject (a "%" is just a character)."""
    query = query.strip().lower()
    if not query:
        return []
    return [(skill, category) for category in categories for skill in category.skills
            if query in skill.name.lower()]


def picker_state(field, selected, categories, form=None, searching=False):
    """Everything the chip_picker macro needs for one picker.
    selected: skill names to show as checked. form: the submitted form when the page is
    re-rendered after a POST (None on a plain GET). The search text is only used when the
    user pressed Search; on any other submit it is ignored."""
    query = form.get(f"{field}_q", "").strip() if form is not None and searching else ""
    results = search_skills(categories, query)
    open_areas = form.getlist(f"{field}_areas") if form is not None else []

    # Search opens the area of every matching skill, so the matches show up in their areas.
    # When exactly one skill matches (e.g. "yoga"), it is picked too.
    open_areas = open_areas + [str(category.id) for _, category in results]
    if len(results) == 1 and results[0][0].name not in selected:
        selected = selected + [results[0][0].name]

    return {
        "selected": selected,
        "open_areas": open_areas,
        "query": query,
        "no_match": bool(query) and not results,
        "min_skills": MIN_SKILLS,
    }

# --- Onboarding ---
# Both steps share onboarding.html; only the question, the field name and the next page change.

def onboarding_step(step, question, field, purpose, next_endpoint):
    """One onboarding step. A POST does one of two things, told apart by the button pressed:
    - Search (action=search): show the same step again with the matching skills, keeping the picks.
    - Continue: needs at least MIN_SKILLS picks, otherwise flash an error and show the step again."""
    categories = get_categories()
    listing_type = "learn" if field == "learns" else "teach"  # how Listing.type stores it

    def render(selected, searching=False, status=200):
        form = request.form if request.method == "POST" else None
        pickers = {field: picker_state(field, selected, categories, form, searching)}
        return render_template("onboarding.html", step=step, question=question, field=field,
                               categories=categories, pickers=pickers,
                               min_skills=MIN_SKILLS), status

    if request.method == "POST":
        chosen = picked_skills(field, categories)
        if request.form.get("action") == "search":
            return render(chosen, searching=True)
        error = min_skills_error(chosen, purpose)
        if error is None:
            save_user_skills(current_user, listing_type, chosen)
            return redirect(url_for(next_endpoint))
        flash(error, "error")
        return render(chosen, status=400)  # the picks stay selected so they aren't lost
    return render(get_user_skills(current_user, listing_type))  # saved skills start selected


@main.route("/onboarding/learn", methods=["GET", "POST"])
@login_required
def onboarding_learn():
    return onboarding_step(1, "What do you want to learn?", "learns", "to learn",
                           "main.onboarding_teach")


@main.route("/onboarding/teach", methods=["GET", "POST"])
@login_required
def onboarding_teach():
    return onboarding_step(2, "What can you share?", "teaches", "to share", "main.dashboard")


# --- Dashboard ---

@main.route("/dashboard")
@login_required
def dashboard():
    """Find people whose skills match the signed-in user's interests."""

    mode = request.args.get("mode", "learner")
    if mode not in ("learner", "sharer", "both"):
        mode = "learner"

    if mode == "both":
        picked_teaching = clean_selection(request.args.getlist("teach_skill"))
        picked_learning = clean_selection(request.args.getlist("learn_skill"))
        matches, teaching_groups, learning_groups = get_two_way_matches(
            current_user, picked_teaching, picked_learning
        )
        return render_template(
            "dashboard.html", mode=mode, matches=matches,
            picked_teaching=picked_teaching, picked_learning=picked_learning,
            teaching_groups=teaching_groups, learning_groups=learning_groups,
            teaching_open=request.args.get("teach_open") == "1",
            learning_open=request.args.get("learn_open") == "1",
        )

    # Learners look for teachers. Sharers look for learners.
    if mode == "sharer":
        my_skills = get_user_skills(current_user, "teach")
        matching_listing_type = "learn"
    else:
        my_skills = get_user_skills(current_user, "learn")
        matching_listing_type = "teach"

    # Primary filter: Everyone ("default") or My Profile ("profile"); one is always selected.
    # Older links used filter=skill for By Skill; those now mean Everyone plus the picked skills.
    filter_mode = request.args.get("filter", "default")
    if filter_mode not in ("default", "profile"):
        filter_mode = "default"

    # Secondary filter: By Skill narrows the primary one. In My Profile, only my own
    # skills can be picked. Clicking a chip's x removes only that skill.
    picked = clean_selection(request.args.getlist("skill"))
    # True when every picked skill was outside My Profile (e.g. typed into the URL):
    # then nobody matches, instead of falling back to all my skills.
    none_of_mine = False
    if filter_mode == "profile":
        none_of_mine = bool(picked) and not any(skill in my_skills for skill in picked)
        picked = [skill for skill in picked if skill in my_skills]
    removed = request.args.get("remove_skill")
    if removed in picked:
        picked.remove(removed)

    # An explicit state keeps removing a chip from reopening a closed dropdown.
    open_state = request.args.get("open")
    filter_open = open_state == "1" if open_state in ("0", "1") else bool(picked)

    if picked:
        wanted = picked            # people with at least one of the picked skills
    elif none_of_mine:
        wanted = []                # the picked skills aren't in my profile, so nobody matches
    elif filter_mode == "profile":
        wanted = my_skills         # people matching my saved skills
    else:
        wanted = None              # everyone with an active listing

    # Find active listings from other users in the database.
    listings = Listing.query.filter(
        Listing.type == matching_listing_type,
        Listing.is_active.is_(True),
        Listing.user_id != current_user.id
    ).all()

    skill_groups = skill_filter_groups(
        get_categories(), listings, picked,
        my_skills if filter_mode == "profile" else None,
    )

    matches_by_user = {}

    for listing in listings:
        skill_name = listing.skill.name

        # In filtered views, skip skills outside the selected set.
        # Default browsing has no skill restriction.
        # Hide people without a matching skill in every filter mode.
        if wanted is not None and skill_name not in wanted:
            continue

        user = listing.user

        # Show each matching person only once, even if several skills match.
        if user.id not in matches_by_user:
            matches_by_user[user.id] = {
                "person": {
                    "name": user.username,
                    "about": about_person(user),
                    "bio": (user.bio or "").strip(),
                    "teaches": get_user_skills(user, "teach"),
                    "learns": get_user_skills(user, "learn"),
                },
                "shared": [],
                "profile_shared": [],
            }

        # Highlight only genuine profile matches, even in Default browsing.
        # Display the skills relevant to the selected filter.
        matches_by_user[user.id]["shared"].append(skill_name)

        # Highlight skills that also match the signed-in user's profile.
        if skill_name in my_skills:
            matches_by_user[user.id]["profile_shared"].append(skill_name)

    matches = list(matches_by_user.values())

    # People with more matching skills appear first.
    matches.sort(
        key=lambda match: (
            -len(match["shared"]),
            match["person"]["name"].lower()
        )
    )

    return render_template(
        "dashboard.html",
        mode=mode,
        filter_mode=filter_mode,
        picked=picked,
        filter_open=filter_open,
        skill_groups=skill_groups,
        matches=matches,
        my_skills=my_skills
    )


# --- Two-way Matches (Issue #44) ---

def get_two_way_matches(user, picked_teaching, picked_learning):
    """Return two-way matches and the teaching/learning dropdown options."""
    my_learns = set(get_user_skills(user, "learn"))
    my_teaches = set(get_user_skills(user, "teach"))

    people = {}
    listings = []

    if my_learns and my_teaches:
        listings = Listing.query.filter(
            Listing.is_active.is_(True),
            Listing.user_id != user.id
        ).all()

        for listing in listings:
            skill = listing.skill.name

            if listing.user_id not in people:
                people[listing.user_id] = {
                    "name": listing.user.username,
                    "about": about_person(listing.user),
                    "bio": (listing.user.bio or "").strip(),
                    "can_teach_me": set(),
                    "wants_from_me": set(),
                }

            person = people[listing.user_id]

            if listing.type == "teach" and skill in my_learns:
                person["can_teach_me"].add(skill)

            if listing.type == "learn" and skill in my_teaches:
                person["wants_from_me"].add(skill)

    # Use the same eligible people for cards and skill options.
    results = []
    matching_user_ids = set()
    for user_id, person in people.items():
        if person["can_teach_me"] and person["wants_from_me"]:
            person["can_teach_me"] = sorted(person["can_teach_me"])
            person["wants_from_me"] = sorted(person["wants_from_me"])
            results.append(person)
            matching_user_ids.add(user_id)

    results.sort(key=lambda person: (
        -(len(person["can_teach_me"]) + len(person["wants_from_me"])),
        person["name"].lower()
    ))

    # Count skills before applying either filter, so selecting one does not hide
    # options in the other. Only genuine exchanges contribute options or counts.
    categories = get_categories()
    teaching_groups = skill_filter_groups(
        categories,
        [listing for listing in listings
         if listing.user_id in matching_user_ids
         and listing.type == "teach" and listing.skill.name in my_learns],
        picked_teaching,
    )
    learning_groups = skill_filter_groups(
        categories,
        [listing for listing in listings
         if listing.user_id in matching_user_ids
         and listing.type == "learn" and listing.skill.name in my_teaches],
        picked_learning,
    )

    # Each populated dropdown narrows the results; its selected skills are alternatives.
    if picked_teaching:
        results = [
            person for person in results
            if set(picked_teaching).intersection(person["can_teach_me"])
        ]
    if picked_learning:
        results = [
            person for person in results
            if set(picked_learning).intersection(person["wants_from_me"])
        ]

    return results, teaching_groups, learning_groups


@main.route("/matches")
@login_required
def matches():
    """Keep older Both ways links working after moving it to the dashboard."""
    params = request.args.to_dict(flat=False)
    params["mode"] = ["both"]
    return redirect(f"{url_for('main.dashboard')}?{urlencode(params, doseq=True)}")


# --- Profile ---

@main.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    """
    The profile has two tabs, each with its own form:
    - details: personal details and optional password/security-question changes.
    - skills: the same pickers as onboarding; both lists need at least MIN_SKILLS skills.
    The hidden "section" field says which form was sent. The Search button in the skills
    tab re-renders the page without saving or validating.
    """
    active_tab = request.args.get("tab", "skills")
    if active_tab not in ("details", "skills"):
        active_tab = "skills"
    categories = get_categories()
    values = profile_values(current_user)
    account_values = profile_account_values(current_user)
    errors = {}
    security_questions = SecurityQuestion.query.order_by(SecurityQuestion.id).all()

    def render(learns, teaches, searching=False, status=200):
        # Search text and open areas only come from a submitted skills form
        sent_skills = request.method == "POST" and request.form.get("section", "skills") == "skills"
        form = request.form if sent_skills else None
        pickers = {"learns": picker_state("learns", learns, categories, form, searching),
                   "teaches": picker_state("teaches", teaches, categories, form, searching)}
        return render_template(
            "profile.html", user=current_user, active_tab=active_tab,
            values=values, account_values=account_values, errors=errors,
            country_options=COUNTRY_OPTIONS, country_codes=COUNTRY_CODES,
            timezone_options=TIMEZONE_OPTIONS, timezone_names=TIMEZONE_NAMES,
            today=date.today().isoformat(),
            categories=categories, pickers=pickers, min_skills=MIN_SKILLS,
            security_questions=security_questions,
            # Which picker the Learn / Share switch shows (kept after a search or a refused save)
            skills_view="teaches" if form and form.get("skills_view") == "teaches" else "learns",
        ), status

    if request.method == "POST":
        section = request.form.get("section", "skills")

        if section == "details":
            active_tab = "details"
            values, changes, errors = validate_profile_details(request.form, current_user)
            account_values, account_changes, account_errors = validate_profile_account(
                request.form, current_user, security_questions,
            )
            errors.update(account_errors)
            if not errors:
                try:
                    for field, value in changes.items():
                        setattr(current_user, field, value)
                    if "security_question" in account_changes:
                        current_user.security_question = account_changes["security_question"]
                        current_user.set_security_answer(account_changes["security_answer"])
                    if "password" in account_changes:
                        current_user.set_password(account_changes["password"])
                    db.session.commit()
                except Exception:
                    db.session.rollback()
                    raise
                flash("Profile saved.", "success")
                return redirect(url_for("main.profile", tab="details"))
            return render(get_user_skills(current_user, "learn"),
                          get_user_skills(current_user, "teach"), status=400)

        if section != "skills":
            abort(400)

        active_tab = "skills"
        learns = picked_skills("learns", categories)
        teaches = picked_skills("teaches", categories)
        if request.form.get("action") == "search":
            return render(learns, teaches, searching=True)

        skill_errors = [min_skills_error(learns, "to learn"), min_skills_error(teaches, "to share")]
        skill_errors = [error for error in skill_errors if error]
        if skill_errors:
            for error in skill_errors:
                flash(error, "error")
            return render(learns, teaches, status=400)  # keep both lists as submitted

        # Save both lists for the signed-in account together, or neither if saving fails.
        try:
            save_user_skills(current_user, "learn", learns, commit=False)
            save_user_skills(current_user, "teach", teaches, commit=False)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        # "Save and filter by these" opens the Learner dashboard with My Profile filtering.
        if request.form.get("then") == "filter":
            return redirect(url_for("main.dashboard", mode="learner", filter="profile"))
        return redirect(url_for("main.dashboard"))

    # Show the details and skills saved for the signed-in account.
    return render(get_user_skills(current_user, "learn"), get_user_skills(current_user, "teach"))


# --- Messages ---

@main.route("/messages")
@login_required
def messages():
    """Everyone I have exchanged messages with, newest conversation first, then people
    I only have lessons with (no messages yet)."""
    conversations = list_conversations(current_user.id)
    listed = {conversation.other_user.id for conversation in conversations}
    return render_template("messages.html", conversations=conversations,
                           lesson_chats=lesson_only_chats(current_user.id, listed))


@main.route("/chat/<name>", methods=["GET", "POST"])
@login_required
def chat(name):
    """My chat with one person. "Connect" on the dashboard opens this page.

    Only messages between me and this person are loaded, and the sender of a new message
    is always me (the signed-in user), never something taken from the form. Lesson requests
    and confirmations that wait for my answer are shown pinned at the top.
    """
    # Check that the person exists in the database.
    other_user = User.query.filter_by(username=name).first()

    if other_user is None or other_user.id == current_user.id:
        abort(404)

    status = 200
    draft = ""
    if request.method == "POST":
        require_form_token()
        try:
            send_message(current_user.id, other_user.id, request.form.get("text", ""))
        except ValueError as error:
            # Show the problem and keep what was typed, so a long message is not lost.
            flash(str(error), "error")
            draft = request.form.get("text", "")
            status = 400
        else:
            # Redirect after sending, so refreshing the page doesn't send the message twice
            return redirect(url_for("main.chat", name=name))

    lesson_requests, lesson_confirmations = lesson_prompts(current_user.id, other_user.id)

    # Messages and lesson steps (requested, accepted, completed) in one list, oldest first,
    # so the chat shows what happened to each lesson right where it happened.
    messages = get_conversation(current_user.id, other_user.id)
    timeline = [(message.created_at, "message", message) for message in messages]
    timeline += [(time, step, lesson)
                 for time, step, lesson in lesson_events(current_user.id, other_user.id)]
    timeline.sort(key=lambda item: item[0])

    return render_template(
        "chat.html", name=name, other_user=other_user, draft=draft,
        about=about_person(other_user), bio=(other_user.bio or "").strip(),
        timeline=timeline,
        lesson_requests=lesson_requests, lesson_confirmations=lesson_confirmations,
        max_length=MAX_MESSAGE_LENGTH,
    ), status
