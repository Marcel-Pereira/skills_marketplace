"""Database models for the skills marketplace (users, skills, listings, lessons, messages)."""
import datetime as dt

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from app import db, login_manager


# Simple function to get the current UTC time. Used as a default value for created_at columns.
def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def calculate_age(date_of_birth, today=None):
    """Return completed years as of today, or None when no birthday is set."""
    if date_of_birth is None:
        return None
    today = today or dt.date.today()
    birthday_pending = (today.month, today.day) < (date_of_birth.month, date_of_birth.day)
    return today.year - date_of_birth.year - birthday_pending


def normalize_string(string):
    """Ignore answer capitalization and surrounding whitespace."""
    return string.strip().casefold()


class SecurityQuestion(db.Model):
    __tablename__ = "security_question"

    id = db.Column(db.Integer, primary_key=True)
    question = db.Column(db.Text, nullable=False, unique=True)


# User table, has login info and profile info
class User(UserMixin, db.Model):
    __tablename__ = "users"  # "user" is a reserved word in PostgreSQL
    __table_args__ = (
        db.CheckConstraint("points >= 0", name="ck_users_points"),
        db.CheckConstraint(
            "reserved_points >= 0 AND reserved_points <= points",
            name="ck_users_reserved_points",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), nullable=False, unique=True)
    username = db.Column(db.String(50), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    security_question_id = db.Column(db.Integer, db.ForeignKey("security_question.id"))
    security_answer_hash = db.Column(db.String(255))
    bio = db.Column(db.Text)
    country_code = db.Column(db.String(2), index=True)  # ISO 3166, e.g. 'AR'
    timezone = db.Column(db.String(50), index=True)     # IANA name
    date_of_birth = db.Column(db.Date)
    points = db.Column(db.Integer, nullable=False, default=3, server_default="3")
    reserved_points = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    listings = db.relationship("Listing", back_populates="user")
    security_question = db.relationship("SecurityQuestion")

    @property
    def age(self):
        return calculate_age(self.date_of_birth)

    @property
    def available_points(self):
        return self.points - self.reserved_points

    def set_password(self, password):
        """Hash a plaintext password before storing it."""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        """Return whether a plaintext password matches the stored hash."""
        return check_password_hash(self.password_hash, password)

    def set_security_answer(self, answer):
        """Store a salted hash of the normalized recovery answer."""
        answer = normalize_string(answer)
        if not answer:
            raise ValueError("Security answer is required.")
        self.security_answer_hash = generate_password_hash(answer)

    def check_security_answer(self, answer):
        """Check a recovery answer; accounts without one cannot recover."""
        answer = normalize_string(answer)
        return bool(
            self.security_answer_hash
            and answer
            and check_password_hash(self.security_answer_hash, answer)
        )


@login_manager.user_loader
def load_user(user_id):
    """Restore the signed-in user from the ID saved in the Flask session."""
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


# Category table, each category can have many skills
class Category(db.Model):
    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False, unique=True)

    skills = db.relationship("Skill", back_populates="category", order_by="Skill.name")


# Skill table, each skill belongs to a category and can have many listings
class Skill(db.Model):
    __tablename__ = "skills"
    __table_args__ = (
        db.UniqueConstraint("category_id", "name", name="uq_skill_category_name"),
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("categories.id"),
                            nullable=False, index=True)

    category = db.relationship("Category", back_populates="skills")
    listings = db.relationship("Listing", back_populates="skill")


# Listing table. Has info about posted teaching or learning listings. Each listing is associated with a user and a skill.
class Listing(db.Model):
    __tablename__ = "listings"
    __table_args__ = (
        db.UniqueConstraint("user_id", "skill_id", "type", name="uq_listing_user_skill_type"),
        db.CheckConstraint("type IN ('teach', 'learn')", name="ck_listing_type"),
        db.CheckConstraint(
            "level IN ('beginner', 'intermediate', 'advanced')", name="ck_listing_level"
        ),
        db.Index("ix_listings_skill_type", "skill_id", "type"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    skill_id = db.Column(db.Integer, db.ForeignKey("skills.id"), nullable=False)
    type = db.Column(db.String(5), nullable=False)  # 'teach' or 'learn'
    level = db.Column(db.String(12))
    description = db.Column(db.Text)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="listings")
    skill = db.relationship("Skill", back_populates="listings")


class Lesson(db.Model):
    """A lesson between a teacher and a learner, from the first request to the point transfer.

    Either person can propose a time (``requested_by_id`` says who). The status then moves:

    - ``requested``: proposed, waiting for the other person. When the learner asked, one
      of their points is already reserved; a teacher's offer reserves nothing yet.
    - ``scheduled``: the other person accepted. One of the learner's points is reserved.
    - ``completed``: after the lesson time both people confirmed it happened, and the
      reserved point moved from the learner to the teacher.
    - ``cancelled``: declined, withdrawn or cancelled before anyone confirmed. If a point
      had been reserved, it was released.

    The learner always pays and the teacher always earns, whoever sent the request.
    """

    __tablename__ = "lessons"
    __table_args__ = (
        db.CheckConstraint("teacher_id != learner_id", name="ck_lesson_participants"),
        db.CheckConstraint(
            "status IN ('requested', 'scheduled', 'completed', 'cancelled')",
            name="ck_lesson_status",
        ),
        # The person who sent the request has to be one of the two people in the lesson.
        db.CheckConstraint(
            "requested_by_id = teacher_id OR requested_by_id = learner_id",
            name="ck_lesson_requester",
        ),
        # A lesson that was accepted (or finished) always records when it was accepted.
        db.CheckConstraint(
            "status NOT IN ('scheduled', 'completed') OR accepted_at IS NOT NULL",
            name="ck_lesson_accepted",
        ),
        # Nobody can confirm a lesson that was never accepted.
        db.CheckConstraint(
            "status != 'requested' OR (teacher_confirmed_at IS NULL "
            "AND learner_confirmed_at IS NULL)",
            name="ck_lesson_unconfirmed_request",
        ),
        db.CheckConstraint(
            "status != 'completed' OR (teacher_confirmed_at IS NOT NULL "
            "AND learner_confirmed_at IS NOT NULL AND completed_at IS NOT NULL)",
            name="ck_lesson_completion",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    learner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    skill_id = db.Column(db.Integer, db.ForeignKey("skills.id"), nullable=False)
    requested_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    scheduled_at = db.Column(db.DateTime, nullable=False)
    status = db.Column(db.String(10), nullable=False, default="requested")
    # Random key created when the request form is opened. Sending the same form twice
    # (double click, page refresh) saves only one lesson because the key is unique.
    booking_key = db.Column(db.String(36), nullable=False, unique=True)
    accepted_at = db.Column(db.DateTime)
    teacher_confirmed_at = db.Column(db.DateTime)
    learner_confirmed_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    teacher = db.relationship("User", foreign_keys=[teacher_id])
    learner = db.relationship("User", foreign_keys=[learner_id])
    requested_by = db.relationship("User", foreign_keys=[requested_by_id])
    skill = db.relationship("Skill")

    @property
    def responder_id(self):
        """The person who has to answer the request: whoever did not send it."""
        return self.learner_id if self.requested_by_id == self.teacher_id else self.teacher_id

    @property
    def learner_asked(self):
        """True when the learner sent the request, so it reserved their point when sent."""
        return self.requested_by_id == self.learner_id

    @property
    def is_past(self):
        """True once the scheduled time has arrived."""
        return self.scheduled_at <= utcnow().replace(tzinfo=None)

    @property
    def can_confirm(self):
        """True for an accepted lesson whose scheduled time has passed."""
        return self.status == "scheduled" and self.is_past

    @property
    def can_cancel(self):
        """True while the lesson can still be cancelled.

        A request can always be declined or withdrawn. An accepted lesson can be cancelled
        until one of the two people confirms it; after that the point stays reserved
        until the other person confirms too.
        """
        if self.status == "requested":
            return True
        return (
            self.status == "scheduled"
            and self.teacher_confirmed_at is None
            and self.learner_confirmed_at is None
        )

    def has_confirmed(self, user_id):
        """True if this person already said the lesson happened."""
        if user_id == self.teacher_id:
            return self.teacher_confirmed_at is not None
        if user_id == self.learner_id:
            return self.learner_confirmed_at is not None
        return False

    def awaits_answer_from(self, user_id):
        """True if this person has to accept or decline the request."""
        return self.status == "requested" and user_id == self.responder_id

    def awaits_confirmation_from(self, user_id):
        """True if the lesson time has passed and this person has not confirmed yet."""
        return (
            self.can_confirm
            and user_id in (self.teacher_id, self.learner_id)
            and not self.has_confirmed(user_id)
        )


# The longest chat message we accept. Checked in messaging.py and again by the database.
MAX_MESSAGE_LENGTH = 2000


class Message(db.Model):
    """One chat message from one person to another. Only these two people can see it.

    A conversation is not stored anywhere: it is simply every message between the same
    two people, found by a query (see messaging.py).
    """

    __tablename__ = "messages"
    __table_args__ = (
        db.CheckConstraint("sender_id != receiver_id", name="ck_message_participants"),
        db.CheckConstraint(
            f"length(body) BETWEEN 1 AND {MAX_MESSAGE_LENGTH}", name="ck_message_length"
        ),
        # The chat between two people reads (sender, receiver) pairs, so it uses the first
        # index for both directions. The inbox also looks for "everything sent to me", which
        # needs an index that starts with receiver_id.
        db.Index("ix_messages_sender_receiver", "sender_id", "receiver_id", "id"),
        db.Index("ix_messages_receiver_sender", "receiver_id", "sender_id", "id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    sender = db.relationship("User", foreign_keys=[sender_id])
    receiver = db.relationship("User", foreign_keys=[receiver_id])
