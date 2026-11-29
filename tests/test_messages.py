"""Chat messages are saved in the database and only the two people in a chat can see them."""
import re

import pytest
from sqlalchemy.exc import IntegrityError

from app import create_app, db
from app.messaging import get_conversation, list_conversations, send_message
from app.models import MAX_MESSAGE_LENGTH, Message, User
from lesson_helpers import PASSWORD, post_form, signed_in_client


def saved_messages(app):
    """Every message in the database as (sender_id, receiver_id, body), oldest first."""
    with app.app_context():
        return [(m.sender_id, m.receiver_id, m.body) for m in Message.query.order_by(Message.id)]


def test_a_sent_message_is_saved_with_its_sender_receiver_and_time(
    app, authenticated_client, people
):
    response = post_form(authenticated_client, "/chat/points-teacher", {"text": "  Hello Piano!  "})
    assert response.status_code == 302
    assert response.headers["Location"] == "/chat/points-teacher"
    # The text is trimmed, and the sender is the signed-in user.
    assert saved_messages(app) == [(people["learner"], people["teacher"], "Hello Piano!")]
    with app.app_context():
        assert Message.query.one().created_at is not None
    assert b"Hello Piano!" in authenticated_client.get("/chat/points-teacher").data


def test_both_people_see_the_same_conversation_in_order(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    post_form(authenticated_client, "/chat/points-teacher", {"text": "message-alpha"})
    post_form(teacher, "/chat/test-user", {"text": "message-beta"})
    post_form(authenticated_client, "/chat/points-teacher", {"text": "message-gamma"})
    for client, other in ((authenticated_client, "points-teacher"), (teacher, "test-user")):
        page = client.get(f"/chat/{other}").get_data(as_text=True)
        assert page.index("message-alpha") < page.index("message-beta") < page.index("message-gamma")


def test_messages_survive_a_restart(tmp_path):
    config = {"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'chat.db'}"}
    first_run = create_app(config)
    with first_run.app_context():
        for name in ("ana", "ben"):
            user = User(username=name, email=f"{name}@example.test")
            user.set_password(PASSWORD)
            db.session.add(user)
        db.session.commit()
        ana, ben = (User.query.filter_by(username=n).one().id for n in ("ana", "ben"))
        send_message(ana, ben, "still here after a restart?")
        db.session.remove()
        db.engine.dispose()

    # A brand new app object on the same database file is what a restarted server is.
    second_run = create_app(config)
    with second_run.app_context():
        assert [m.body for m in get_conversation(ana, ben)] == ["still here after a restart?"]
        db.session.remove()
        db.engine.dispose()


def test_each_person_only_sees_their_own_conversations(app, authenticated_client, people):
    post_form(authenticated_client, "/chat/points-teacher", {"text": "our private plan"})
    outsider = signed_in_client(app, "points-outsider")

    # The outsider has no messages at all, and cannot read the chat by guessing its address.
    assert b"our private plan" not in outsider.get("/messages").data
    assert b"points-teacher" not in outsider.get("/messages").data
    assert b"our private plan" not in outsider.get("/chat/test-user").data
    assert b"our private plan" not in outsider.get("/chat/points-teacher").data

    # The other person in the chat does see it, in their own inbox.
    teacher = signed_in_client(app, "points-teacher")
    assert b"our private plan" in teacher.get("/messages").data


def test_the_made_up_sample_chat_is_gone(authenticated_client, people):
    page = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    assert "I'd love to learn some Spanish" not in page
    assert "No chats yet" in authenticated_client.get("/messages").get_data(as_text=True)


def test_the_sender_comes_from_the_session_not_from_the_form(app, authenticated_client, people):
    post_form(authenticated_client, "/chat/points-teacher", {
        "text": "hi", "sender_id": people["outsider"], "receiver_id": people["outsider"],
    })
    assert saved_messages(app) == [(people["learner"], people["teacher"], "hi")]


@pytest.mark.parametrize("text", ["", "   ", "\n\t "])
def test_empty_messages_are_refused(app, authenticated_client, people, text):
    assert post_form(authenticated_client, "/chat/points-teacher", {"text": text}).status_code == 400
    assert saved_messages(app) == []


def test_message_length_limit(app, authenticated_client, people):
    exactly_max = "a" * MAX_MESSAGE_LENGTH
    assert post_form(authenticated_client, "/chat/points-teacher", {"text": exactly_max}).status_code == 302

    too_long = "b" * (MAX_MESSAGE_LENGTH + 1)
    response = post_form(authenticated_client, "/chat/points-teacher", {"text": too_long})
    assert response.status_code == 400
    # What was typed is given back in the field, so a long message is not lost.
    assert too_long in response.get_data(as_text=True)
    assert len(saved_messages(app)) == 1


def test_message_text_is_escaped(app, authenticated_client, people):
    post_form(authenticated_client, "/chat/points-teacher", {"text": "<script>alert(1)</script>"})
    page = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_chat_pages_require_login(client, people):
    assert client.get("/chat/points-teacher").status_code == 302
    assert client.get("/messages").status_code == 302
    assert client.post("/chat/points-teacher", data={"text": "hi"}).status_code == 302


def test_sending_needs_the_form_token(app, authenticated_client, people):
    assert authenticated_client.post("/chat/points-teacher", data={"text": "hi"}).status_code == 400
    wrong = {"text": "hi", "form_token": "not-the-session-token"}
    assert authenticated_client.post("/chat/points-teacher", data=wrong).status_code == 400
    assert saved_messages(app) == []


def test_the_chat_form_carries_the_real_session_token(app, authenticated_client, people):
    page = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    token = re.search(r'name="form_token" value="([^"]+)"', page).group(1)
    response = authenticated_client.post(
        "/chat/points-teacher", data={"text": "sent with the rendered token", "form_token": token}
    )
    assert response.status_code == 302
    assert len(saved_messages(app)) == 1


def test_chat_with_yourself_or_a_stranger_is_404(authenticated_client, people):
    assert authenticated_client.get("/chat/test-user").status_code == 404
    assert authenticated_client.get("/chat/Nobody").status_code == 404
    assert post_form(authenticated_client, "/chat/test-user", {"text": "hi"}).status_code == 404


def test_inbox_lists_each_person_once_newest_conversation_first(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    post_form(authenticated_client, "/chat/points-teacher", {"text": "older chat"})
    post_form(teacher, "/chat/test-user", {"text": "reply from teacher"})
    post_form(authenticated_client, "/chat/points-outsider", {"text": "newer chat"})

    page = authenticated_client.get("/messages").get_data(as_text=True)
    # One card (one heading) per person, the newest conversation first.
    assert page.count("<h3>points-teacher</h3>") == 1
    assert page.count("<h3>points-outsider</h3>") == 1
    assert page.index("<h3>points-outsider</h3>") < page.index("<h3>points-teacher</h3>")
    assert "You: newer chat" in page                          # I sent the newest one here
    assert "points-teacher: reply from teacher" in page       # they sent the newest one here
    assert "older chat" not in page                           # only the newest message is a preview


def test_inbox_preview_is_shortened(app, authenticated_client, people):
    post_form(authenticated_client, "/chat/points-teacher", {"text": "x" * 300})
    assert "x" * 300 not in authenticated_client.get("/messages").get_data(as_text=True)


def test_get_conversation_returns_only_the_latest_messages_oldest_first(app, people):
    with app.app_context():
        for number in range(5):
            send_message(people["learner"], people["teacher"], f"message {number}")
        send_message(people["learner"], people["outsider"], "someone else")
        bodies = [m.body for m in get_conversation(people["learner"], people["teacher"], limit=3)]
        assert bodies == ["message 2", "message 3", "message 4"]


def test_list_conversations_returns_the_other_person_and_the_newest_message(app, people):
    with app.app_context():
        send_message(people["learner"], people["teacher"], "one")
        send_message(people["teacher"], people["learner"], "two")
        send_message(people["outsider"], people["learner"], "three")
        rows = list_conversations(people["learner"])
        assert [(row.other_user.username, row.last_message.body) for row in rows] == [
            ("points-outsider", "three"), ("points-teacher", "two"),
        ]
        # The teacher's inbox has only the conversation with the learner.
        assert [row.other_user.username for row in list_conversations(people["teacher"])] == ["test-user"]


def test_the_database_itself_refuses_bad_messages(app, people):
    with app.app_context():
        for sender, receiver, body in (
            (people["learner"], people["learner"], "to myself"),
            (people["learner"], people["teacher"], ""),
            (people["learner"], people["teacher"], "z" * (MAX_MESSAGE_LENGTH + 1)),
        ):
            db.session.add(Message(sender_id=sender, receiver_id=receiver, body=body))
            with pytest.raises(IntegrityError):
                db.session.commit()
            db.session.rollback()
