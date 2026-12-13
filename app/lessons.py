"""Lesson requests, scheduling and the point transfer between learner and teacher.

How a lesson moves through its statuses (see the Lesson model for the full description):

1. Either person sends a *request*: a skill, a time, and who teaches.   -> ``requested``
   The learner's point is reserved when the learner commits:
   - the learner asks to learn: reserved right away, when the request is sent;
   - the teacher offers to teach: reserved when the learner accepts.
2. The other person *accepts* (a teacher's offer reserves the point now) -> ``scheduled``
   (or *declines*, or the sender *withdraws*: a reserved point is released) -> ``cancelled``
3. After the lesson time, each person says whether the lesson happened. When both
   confirm, one point moves from the learner to the teacher.        -> ``completed``
   Until someone confirms, either person can still cancel and the reserved point is
   released. After the first confirmation the lesson can no longer be cancelled, so the
   point stays reserved until the other person confirms too.

Every change of status and every change of points happens in ONE database transaction,
using conditional UPDATE statements ("only if the lesson is still in this status"). That
way a double click, a retried form or two people answering at the same moment can never
reserve, release or pay the same point twice.

The functions without a leading ``@lessons.route`` are the "domain" part: they know the
rules and raise ValueError with a readable message when a rule is broken. The routes at
the bottom of the file only read the form, call these functions and show the result.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from uuid import UUID, uuid4

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import and_, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload

from app import db
from app.models import Lesson, Listing, Skill, User
from app.profile_forms import TIMEZONE_NAMES
from app.security import require_form_token

lessons = Blueprint("lessons", __name__, url_prefix="/lessons")

# The two roles a person can take when sending a request.
LEARN = "learn"  # "I want to learn from the other person"
TEACH = "teach"  # "I offer to teach the other person"


@lessons.before_request
def protect_lesson_forms():
    """Reject lesson form posts that do not carry this session's form token."""
    if request.method == "POST" and current_user.is_authenticated:
        require_form_token()


def now_utc():
    """Use naive UTC values consistently with database DateTime columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def lesson_for_user(lesson_id, user_id):
    """Return the lesson, or stop with 404 if it does not exist or the user is not in it.

    Answering 404 (not 403) for other people's lessons avoids revealing that they exist.
    """
    lesson = db.session.get(Lesson, lesson_id)
    if lesson is None or user_id not in (lesson.teacher_id, lesson.learner_id):
        abort(404)
    return lesson


def skills_taught_by(user_id):
    """Return the skills this person currently offers to teach, sorted by name."""
    return (
        Skill.query.join(Listing)
        .filter(Listing.user_id == user_id, Listing.type == "teach", Listing.is_active.is_(True))
        .options(joinedload(Skill.category))
        .order_by(Skill.name)
        .all()
    )


def existing_request(booking_key, requester_id, learner_id, teacher_id, skill_id, scheduled_at):
    """Return the lesson already saved for this form key, if the details are identical.

    This is what makes a retried form safe: sending the same form again returns the same
    lesson instead of creating a second one. If the key was used for *different* details
    the form is not a retry, so we refuse instead of silently ignoring the new details.
    """
    lesson = Lesson.query.filter_by(booking_key=booking_key).first()
    if lesson is not None and (
        lesson.requested_by_id, lesson.learner_id, lesson.teacher_id,
        lesson.skill_id, lesson.scheduled_at,
    ) != (requester_id, learner_id, teacher_id, skill_id, scheduled_at):
        raise ValueError("Open the request form again to ask for a different lesson.")
    return lesson


def request_lesson(requester_id, other_id, role, skill_id, scheduled_at, booking_key):
    """Save a lesson request from one person to another and return the new lesson.

    ``role`` says what the requester wants: LEARN (learn from the other person) or TEACH
    (teach the other person). The learner and teacher of the lesson follow from it.
    The lesson starts as ``requested``. When the learner sends it, one of their points is
    reserved now (in the same transaction); a teacher's offer reserves nothing until the
    learner accepts it.
    Sending the same ``booking_key`` again returns the lesson saved the first time.
    """
    booking_key = str(UUID(booking_key))
    if role not in (LEARN, TEACH):
        raise ValueError("Choose whether you want to learn or to teach.")
    if scheduled_at.tzinfo is not None:
        scheduled_at = scheduled_at.astimezone(timezone.utc).replace(tzinfo=None)
    learner_id, teacher_id = (
        (requester_id, other_id) if role == LEARN else (other_id, requester_id)
    )

    existing = existing_request(
        booking_key, requester_id, learner_id, teacher_id, skill_id, scheduled_at
    )
    if existing is not None:
        return existing
    if requester_id == other_id:
        raise ValueError("Choose another person for this lesson.")
    if scheduled_at <= now_utc():
        raise ValueError("Choose a future lesson time.")
    learner = db.session.get(User, learner_id)
    teacher = db.session.get(User, teacher_id)
    if learner is None or teacher is None:
        raise ValueError("Choose an existing teacher and learner.")
    offered = Listing.query.filter_by(
        user_id=teacher_id, skill_id=skill_id, type="teach", is_active=True
    ).first()
    if offered is None:
        raise ValueError("Choose a skill the teacher currently teaches.")
    # The same two people can't have two open lessons at the same time (whatever the skill).
    same_time = Lesson.query.filter(
        or_(
            and_(Lesson.teacher_id == teacher_id, Lesson.learner_id == learner_id),
            and_(Lesson.teacher_id == learner_id, Lesson.learner_id == teacher_id),
        ),
        Lesson.scheduled_at == scheduled_at,
        Lesson.status.in_(("requested", "scheduled")),
    ).first()
    if same_time is not None:
        raise ValueError("You already have a lesson with this person at that time. Pick another time.")

    try:
        if role == LEARN:
            # The learner commits by asking: reserve the point now, only if one is free.
            reservation = db.session.execute(
                update(User).where(User.id == learner_id, User.points > User.reserved_points)
                .values(reserved_points=User.reserved_points + 1)
            )
            if reservation.rowcount != 1:
                raise ValueError("You need one available point to ask for a lesson.")
        lesson = Lesson(
            learner_id=learner_id, teacher_id=teacher_id, skill_id=skill_id,
            requested_by_id=requester_id, scheduled_at=scheduled_at,
            booking_key=booking_key, status="requested",
        )
        db.session.add(lesson)
        db.session.commit()
        return lesson
    except IntegrityError:
        # A simultaneous retry may have inserted the same unique booking key.
        db.session.rollback()
        existing = existing_request(
            booking_key, requester_id, learner_id, teacher_id, skill_id, scheduled_at
        )
        if existing is not None:
            return existing
        raise
    except Exception:
        db.session.rollback()
        raise


def accept_lesson(lesson_id, user_id):
    """Accept a request: the lesson becomes ``scheduled``.

    Only the person who *received* the request can accept it, and only while its time is
    still in the future. When the teacher offered the lesson, accepting is the learner's
    commitment, so their point is reserved now, in the same transaction: with no available
    point nothing changes and the request stays open. A learner's own request already
    reserved its point when it was sent.
    Accepting an already accepted lesson (a double click) changes nothing.
    """
    lesson = lesson_for_user(lesson_id, user_id)
    now = now_utc()
    try:
        acceptance = db.session.execute(
            update(Lesson).where(
                Lesson.id == lesson_id, Lesson.status == "requested",
                Lesson.requested_by_id != user_id, Lesson.scheduled_at > now,
            ).values(status="scheduled", accepted_at=now)
        )
        if acceptance.rowcount == 1:
            if not lesson.learner_asked:
                reservation = db.session.execute(
                    update(User).where(User.id == lesson.learner_id, User.points > User.reserved_points)
                    .values(reserved_points=User.reserved_points + 1)
                )
                if reservation.rowcount != 1:
                    raise ValueError(
                        "You need one available point before you can accept this lesson."
                    )
            db.session.commit()
            return lesson

        # Nothing was changed: find out why, so the message is useful.
        lesson = db.session.get(Lesson, lesson_id, populate_existing=True)
        if lesson.requested_by_id == user_id:
            raise ValueError("You sent this request. The other person has to answer it.")
        if lesson.status == "cancelled":
            raise ValueError("This request was cancelled.")
        if lesson.status == "requested":
            raise ValueError("The proposed time has passed. Ask for a new time instead.")
        return lesson  # already accepted (or even completed): nothing left to do
    except Exception:
        db.session.rollback()
        raise


def confirm_lesson(lesson_id, user_id):
    """Record one participant's confirmation and pay exactly once when both agree."""
    lesson = lesson_for_user(lesson_id, user_id)
    confirmation = Lesson.learner_confirmed_at
    if user_id == lesson.teacher_id:
        confirmation = Lesson.teacher_confirmed_at
    now = now_utc()
    try:
        # This write serializes competing confirmation/cancellation requests.
        db.session.execute(
            update(Lesson).where(
                Lesson.id == lesson_id, Lesson.status == "scheduled",
                Lesson.scheduled_at <= now, confirmation.is_(None),
            ).values({confirmation: now})
        )
        lesson = db.session.get(Lesson, lesson_id, populate_existing=True)
        if lesson.status == "cancelled":
            raise ValueError("This lesson was cancelled.")
        if lesson.status == "requested":
            raise ValueError("Accept the request before confirming the lesson.")
        if lesson.scheduled_at > now:
            raise ValueError("Confirm after the scheduled lesson time.")

        completion = db.session.execute(
            update(Lesson).where(
                Lesson.id == lesson_id, Lesson.status == "scheduled",
                Lesson.teacher_confirmed_at.is_not(None),
                Lesson.learner_confirmed_at.is_not(None),
            ).values(status="completed", completed_at=now)
        )
        if completion.rowcount == 1:
            # Consistent user order also avoids deadlocks on databases with row locks.
            db.session.execute(
                db.select(User.id).where(User.id.in_([lesson.learner_id, lesson.teacher_id]))
                .order_by(User.id).with_for_update()
            ).all()
            debit = db.session.execute(
                update(User).where(
                    User.id == lesson.learner_id, User.points >= 1, User.reserved_points >= 1,
                ).values(points=User.points - 1, reserved_points=User.reserved_points - 1)
            )
            credit = db.session.execute(
                update(User).where(User.id == lesson.teacher_id).values(points=User.points + 1)
            )
            if debit.rowcount != 1 or credit.rowcount != 1:
                raise ValueError("The reserved point could not be transferred. Please try again.")
        db.session.commit()
        return lesson
    except Exception:
        db.session.rollback()
        raise


def release_point(lesson):
    """Give the learner's reserved point back (part of the caller's transaction)."""
    release = db.session.execute(
        update(User).where(User.id == lesson.learner_id, User.reserved_points >= 1)
        .values(reserved_points=User.reserved_points - 1)
    )
    if release.rowcount != 1:
        raise ValueError("The reserved point could not be released. Please try again.")


def cancel_lesson(lesson_id, user_id):
    """Decline, withdraw or cancel a lesson. Either person in the lesson can do it.

    - A ``requested`` lesson ends as ``cancelled``. The person who received it is
      declining, the person who sent it is withdrawing. If the learner sent it, the point
      it reserved is released.
    - A ``scheduled`` lesson can be cancelled until one person has confirmed it. The
      reserved point becomes available to the learner again.
    - Once one person has confirmed, cancelling is refused: the point stays reserved
      until the other person confirms too.

    Cancelling an already cancelled lesson changes nothing.
    """
    lesson = lesson_for_user(lesson_id, user_id)
    try:
        # Each UPDATE names the exact status it expects, so we know whether a point was
        # reserved (and must be released) without reading it first.
        declined = db.session.execute(
            update(Lesson).where(Lesson.id == lesson_id, Lesson.status == "requested")
            .values(status="cancelled")
        )
        if declined.rowcount == 1 and lesson.learner_asked:
            release_point(lesson)  # the learner's request had reserved it
        if declined.rowcount != 1:
            cancellation = db.session.execute(
                update(Lesson).where(
                    Lesson.id == lesson_id, Lesson.status == "scheduled",
                    Lesson.teacher_confirmed_at.is_(None), Lesson.learner_confirmed_at.is_(None),
                ).values(status="cancelled")
            )
            if cancellation.rowcount == 1:
                release_point(lesson)
            else:
                lesson = db.session.get(Lesson, lesson_id, populate_existing=True)
                if lesson.status == "scheduled":
                    raise ValueError(
                        "Someone already confirmed this lesson, so it can't be cancelled. "
                        "The point stays reserved until both of you confirm."
                    )
                if lesson.status == "completed":
                    raise ValueError("This lesson is already completed.")
        db.session.commit()
        return lesson
    except Exception:
        db.session.rollback()
        raise


def lesson_prompts(user_id, other_id):
    """Find what this person has to answer in their chat with ``other_id``.

    Returns ``(requests, confirmations)``, two lists of lessons between these two people:

    - requests: lessons the other person proposed and this person has not answered yet
      (to accept or decline);
    - confirmations: accepted lessons whose time has passed and that this person has not
      confirmed yet (did the lesson happen?).

    The chat page shows each of them as a pinned box at the top.
    """
    between_them = or_(
        and_(Lesson.teacher_id == user_id, Lesson.learner_id == other_id),
        and_(Lesson.teacher_id == other_id, Lesson.learner_id == user_id),
    )
    open_lessons = (
        Lesson.query.filter(between_them, Lesson.status.in_(("requested", "scheduled")))
        .options(selectinload(Lesson.skill))
        .order_by(Lesson.scheduled_at, Lesson.id)
        .all()
    )
    requests = [lesson for lesson in open_lessons if lesson.awaits_answer_from(user_id)]
    confirmations = [lesson for lesson in open_lessons if lesson.awaits_confirmation_from(user_id)]
    return requests, confirmations


def lesson_events(user_id, other_id):
    """Every lesson step between these two people, for the chat: who asked, who accepted,
    who confirmed first, and when it was completed. Returns a list of ``(time, step, lesson)``
    with step one of "requested", "accepted", "confirmed" or "completed". Cancelled lessons keep their "requested" line,
    which then says it was cancelled (there is no cancel time saved).
    """
    between_them = or_(
        and_(Lesson.teacher_id == user_id, Lesson.learner_id == other_id),
        and_(Lesson.teacher_id == other_id, Lesson.learner_id == user_id),
    )
    events = []
    for lesson in Lesson.query.filter(between_them).options(selectinload(Lesson.skill)).all():
        for step, time in (("requested", lesson.created_at), ("accepted", lesson.accepted_at),
                           ("completed", lesson.completed_at)):
            if time is not None:
                events.append((time.replace(tzinfo=None), step, lesson))
        # While only one person has confirmed, show that confirmation (once both have,
        # the "completed" line says it all).
        if lesson.status == "scheduled":
            first = lesson.teacher_confirmed_at or lesson.learner_confirmed_at
            if first is not None:
                events.append((first.replace(tzinfo=None), "confirmed", lesson))
    return events


def lesson_only_chats(user_id, skip_ids):
    """People I have lessons with but no messages yet (``skip_ids`` are already in my inbox).

    Returns ``(other_user, newest_lesson)`` pairs, newest lesson first, so a lesson request
    shows up in Messages even before anyone writes.
    """
    mine = Lesson.query.filter(or_(Lesson.teacher_id == user_id, Lesson.learner_id == user_id))
    chats = {}
    for lesson in mine.options(selectinload(Lesson.skill)).order_by(Lesson.created_at.desc()):
        other = lesson.learner if lesson.teacher_id == user_id else lesson.teacher
        if other.id not in skip_ids and other.id not in chats:
            chats[other.id] = (other, lesson)
    return list(chats.values())


# --- Pages ---

def render_lessons(status=200):
    """Show the signed-in person's lessons, optionally limited to one allowed status."""
    status_filters = {
        "all": "All", "requested": "Requests", "scheduled": "Scheduled",
        "completed": "Completed", "cancelled": "Cancelled",
    }
    selected_status = request.args.get("status", "all")
    if selected_status not in status_filters:
        selected_status = "all"
    query = Lesson.query.filter(or_(
        Lesson.teacher_id == current_user.id, Lesson.learner_id == current_user.id,
    ))
    if selected_status != "all":
        query = query.filter(Lesson.status == selected_status)
    saved_lessons = query.options(
        selectinload(Lesson.teacher), selectinload(Lesson.learner), selectinload(Lesson.skill),
    ).order_by(Lesson.scheduled_at.desc(), Lesson.id.desc()).all()
    lesson_list_url = (
        url_for("lessons.index", status=selected_status)
        if selected_status != "all" else url_for("lessons.index")
    )
    return render_template(
        "lessons.html", lessons=saved_lessons, status_filters=status_filters,
        selected_status=selected_status, lesson_list_url=lesson_list_url,
    ), status


def go_back(default_endpoint):
    """Redirect to the page the form was sent from, or to ``default_endpoint``.

    Forms inside the chat send a hidden ``next`` field with the chat address. Only paths
    on this site are accepted, so the field cannot be used to send people elsewhere.
    """
    target = request.form.get("next", "")
    if target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return redirect(target)
    return redirect(url_for(default_endpoint))


@lessons.get("")
@login_required
def index():
    """List all my lessons: requested, scheduled, completed and cancelled."""
    return render_lessons()


@lessons.route("/request/<int:other_id>", methods=["GET", "POST"])
@login_required
def new_request(other_id):
    """Form to propose a lesson to another person. Opened from the chat with them.

    The skill menu has two groups: the skills the other person teaches (I would learn)
    and the skills I teach (I would teach). The chosen option looks like ``learn:12`` or
    ``teach:12``, so no JavaScript is needed to know which role was picked.
    """
    other = db.get_or_404(User, other_id)
    if other_id == current_user.id:
        abort(404)
    learn_skills = skills_taught_by(other_id) if current_user.available_points > 0 else []
    teach_skills = skills_taught_by(current_user.id)

    values = request.form
    booking_key = values.get("booking_key") or str(uuid4())
    my_zone = current_user.timezone if current_user.timezone in TIMEZONE_NAMES else "UTC"
    their_zone = other.timezone if other.timezone in TIMEZONE_NAMES else None
    status = 200
    if request.method == "POST":
        try:
            role, _, raw_skill_id = values.get("option", "").partition(":")
            skill_id = int(raw_skill_id)
            scheduled_at = datetime.strptime(values.get("scheduled_at", ""), "%Y-%m-%dT%H:%M")
            # The time is typed in my own timezone (UTC if I haven't set one); request_lesson
            # turns a time with a timezone into UTC before saving it.
            scheduled_at = scheduled_at.replace(tzinfo=ZoneInfo(my_zone))
            booking_key = str(UUID(values.get("booking_key", "")))
        except ValueError:
            flash("Choose a skill and a valid lesson time, then try again.", "error")
            booking_key = str(uuid4())
            status = 400
        else:
            try:
                lesson = request_lesson(
                    current_user.id, other_id, role, skill_id, scheduled_at, booking_key
                )
            except ValueError as error:
                flash(str(error), "error")
                status = 400
            else:
                if lesson.status == "requested":
                    flash(
                        f"Your request was sent to {other.username}. "
                        "They can accept or decline it in your chat.", "success",
                    )
                else:
                    # Retrying an old form returns its saved lesson, which may have moved on.
                    state_message = {
                        "scheduled": "This lesson has already been accepted.",
                        "completed": "This lesson is already completed.",
                        "cancelled": "This lesson was cancelled.",
                    }[lesson.status]
                    flash(f"{state_message} No new request was sent.", "info")
                return redirect(url_for("lessons.index"))
    return render_template(
        "request_lesson.html", other=other, learn_skills=learn_skills,
        teach_skills=teach_skills, values=values, booking_key=booking_key,
        min_time=datetime.now(ZoneInfo(my_zone)).strftime("%Y-%m-%dT%H:%M"),
        my_zone=my_zone, their_zone=their_zone,
    ), status


@lessons.post("/<int:lesson_id>/accept")
@login_required
def accept(lesson_id):
    """Accept a lesson request sent to me (reserves the learner's point)."""
    try:
        accept_lesson(lesson_id, current_user.id)
    except ValueError as error:
        flash(str(error), "error")
        return go_back("lessons.index")  # a redirect, so refreshing doesn't send the form again
    flash("Lesson accepted. One point is reserved until the lesson is confirmed.", "success")
    return go_back("lessons.index")


@lessons.post("/<int:lesson_id>/confirm")
@login_required
def confirm(lesson_id):
    """Say that the lesson happened. The point moves once both people have said so."""
    try:
        lesson = confirm_lesson(lesson_id, current_user.id)
    except ValueError as error:
        flash(str(error), "error")
        return go_back("lessons.index")  # a redirect, so refreshing doesn't send the form again
    if lesson.status == "completed":
        flash("Lesson completed. One point moved from the learner to the teacher.", "success")
    else:
        flash("Your confirmation is saved. Waiting for the other person.", "success")
    return go_back("lessons.index")


@lessons.post("/<int:lesson_id>/cancel")
@login_required
def cancel(lesson_id):
    """Decline a request, withdraw my own request, or cancel a lesson nobody confirmed."""
    try:
        lesson = cancel_lesson(lesson_id, current_user.id)
    except ValueError as error:
        flash(str(error), "error")
        return go_back("lessons.index")  # a redirect, so refreshing doesn't send the form again
    # A point was reserved if the lesson was accepted, or if the learner sent the request.
    if lesson.accepted_at:
        flash("Lesson cancelled. The reserved point is available again.", "success")
    elif lesson.learner_asked:
        flash("Request cancelled. The reserved point is available again.", "success")
    else:
        flash("Request cancelled. No points were involved.", "success")
    return go_back("lessons.index")
