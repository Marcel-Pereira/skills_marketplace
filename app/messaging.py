"""Chat messages: saving them and reading conversations.

This module only talks to the database. It does not know about requests, sessions or
templates, so the routes in routes.py stay short and everything here can be tested
without a browser. Problems the person can fix (an empty message, a message that is
too long) are reported by raising ValueError with a readable message.
"""
from collections import namedtuple

from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import joinedload

from app import db
from app.models import MAX_MESSAGE_LENGTH, Message, User

# How many messages the chat page loads at once. Older messages stay in the database.
CHAT_PAGE_SIZE = 200

# One line of the inbox: the other person and the newest message of that conversation.
Conversation = namedtuple("Conversation", ["other_user", "last_message"])


def clean_message_body(raw_text):
    """Trim the text typed by the sender and check that it can be sent.

    Raises ValueError when nothing is left after trimming, or when it is longer than
    MAX_MESSAGE_LENGTH characters. Line breaks inside the text are kept.
    """
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Write a message before sending.")
    if len(text) > MAX_MESSAGE_LENGTH:
        raise ValueError(f"Messages can have at most {MAX_MESSAGE_LENGTH} characters.")
    return text


def send_message(sender_id, receiver_id, raw_text):
    """Save a message from one person to another and return it.

    The sender always comes from the signed-in session (never from the form), so nobody
    can write in someone else's name.
    """
    text = clean_message_body(raw_text)
    if sender_id == receiver_id:
        raise ValueError("You can't send a message to yourself.")
    if db.session.get(User, receiver_id) is None:
        raise ValueError("That person does not exist.")

    message = Message(sender_id=sender_id, receiver_id=receiver_id, body=text)
    try:
        db.session.add(message)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return message


def get_conversation(user_id, other_id, limit=CHAT_PAGE_SIZE):
    """Return the latest messages between two people, oldest first.

    The filter only matches messages where one of the two is the sender and the other is
    the receiver, so a third person can never get these rows. Messages are ordered by id
    (the order they were saved in), which is stable even when two share a timestamp.
    """
    between_them = or_(
        and_(Message.sender_id == user_id, Message.receiver_id == other_id),
        and_(Message.sender_id == other_id, Message.receiver_id == user_id),
    )
    newest_first = (
        Message.query.filter(between_them).order_by(Message.id.desc()).limit(limit).all()
    )
    return list(reversed(newest_first))


def list_conversations(user_id):
    """Return one Conversation per person this user has exchanged messages with.

    The newest conversation comes first. A single query finds the newest message of every
    conversation: messages are grouped by "the other person" (the receiver when I sent it,
    the sender when I received it), and the highest message id of each group is the newest.
    """
    other_person = case(
        (Message.sender_id == user_id, Message.receiver_id), else_=Message.sender_id
    )
    newest_ids = (
        db.select(func.max(Message.id).label("last_id"))
        .where(or_(Message.sender_id == user_id, Message.receiver_id == user_id))
        .group_by(other_person)
        .subquery()
    )
    last_messages = (
        Message.query.join(newest_ids, Message.id == newest_ids.c.last_id)
        .options(joinedload(Message.sender), joinedload(Message.receiver))
        .order_by(Message.id.desc())
        .all()
    )
    return [
        Conversation(
            other_user=message.receiver if message.sender_id == user_id else message.sender,
            last_message=message,
        )
        for message in last_messages
    ]
