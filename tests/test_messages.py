"""Chat messages are saved in the database and only the two people in a chat can see them."""
import re

import pytest
from sqlalchemy.exc import IntegrityError

from app import create_app, db
from app.messaging import get_conversation, list_conversations, send_message
from app.models import MAX_MESSAGE_LENGTH, Message, User
from lesson_helpers import PASSWORD, post_form, requested_lesson, signed_in_client


def saved_messages(app):
    """Every message in the database as (sender_id, receiver_id, body), oldest first."""
    with app.app_context():
        return [(m.sender_id, m.receiver_id, m.body) for m in Message.query.order_by(Message.id)]


def test_sending_before_a_form_token_exists_is_rejected(app, authenticated_client, people):
    with authenticated_client.session_transaction() as session:
        session.pop("form_token", None)

    response = authenticated_client.post("/chat/points-teacher", data={"text": "Must not be sent"})

    assert response.status_code == 400
    assert saved_messages(app) == []


def test_a_sent_message_is_saved_and_shown_in_the_chat(app, authenticated_client, people):
    response = post_form(authenticated_client, "/chat/points-teacher", {"text": "  Hello Piano!  "})
    assert response.status_code == 302
    assert response.headers["Location"] == "/chat/points-teacher"
    # The text is trimmed, and the sender is the signed-in user.
    assert saved_messages(app) == [(people["learner"], people["teacher"], "Hello Piano!")]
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
    inbox = outsider.get("/messages").data
    assert b"our private plan" not in inbox
    assert b"points-teacher" not in inbox
    assert b"our private plan" not in outsider.get("/chat/test-user").data
    assert b"our private plan" not in outsider.get("/chat/points-teacher").data

    # The other person in the chat does see it, in their own inbox.
    teacher = signed_in_client(app, "points-teacher")
    assert b"our private plan" in teacher.get("/messages").data


@pytest.mark.parametrize("url,empty_state", [
    ("/chat/points-teacher", "Say hi to points-teacher"),
    ("/messages", "No chats yet"),
])
def test_empty_chats_show_how_to_start_a_conversation(authenticated_client, people, url, empty_state):
    assert empty_state in authenticated_client.get(url).get_data(as_text=True)


def test_the_sender_comes_from_the_session_not_from_the_form(app, authenticated_client, people):
    post_form(authenticated_client, "/chat/points-teacher", {
        "text": "hi", "sender_id": people["outsider"], "receiver_id": people["outsider"],
    })
    assert saved_messages(app) == [(people["learner"], people["teacher"], "hi")]


@pytest.mark.parametrize("form", [{}, {"text": ""}, {"text": "\n\t "}],
                         ids=["missing-text", "empty-text", "whitespace-text"])
def test_empty_messages_are_refused(app, authenticated_client, people, form):
    assert post_form(authenticated_client, "/chat/points-teacher", form).status_code == 400
    assert saved_messages(app) == []


@pytest.mark.parametrize("length,status,saved", [
    (MAX_MESSAGE_LENGTH, 200, True),
    (MAX_MESSAGE_LENGTH + 1, 400, False),
], ids=["at-limit", "over-limit"])
def test_message_length_limit(app, authenticated_client, people, length, status, saved):
    text = "x" * length
    response = post_form(authenticated_client, "/chat/points-teacher", {"text": text},
                         follow_redirects=True)
    assert response.status_code == status
    # Sent messages appear in the chat; rejected messages remain in the draft field.
    assert text in response.get_data(as_text=True)
    expected = [(people["learner"], people["teacher"], text)] if saved else []
    assert saved_messages(app) == expected


def test_message_text_is_escaped(app, authenticated_client, people):
    post_form(authenticated_client, "/chat/points-teacher", {"text": "<script>alert(1)</script>"})
    page = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_chat_pages_require_login(client, people):
    assert client.get("/chat/points-teacher").status_code == 302
    assert client.get("/messages").status_code == 302
    assert client.post("/chat/points-teacher", data={"text": "hi"}).status_code == 302


@pytest.mark.parametrize("token_fields", [
    {},
    {"form_token": "not-the-session-token"},
    {"form_token": "不正なトークン"},
], ids=["missing", "wrong", "unicode"])
def test_sending_needs_the_form_token(app, authenticated_client, people, token_fields):
    authenticated_client.get("/chat/points-teacher")
    response = authenticated_client.post("/chat/points-teacher", data={"text": "hi", **token_fields})
    assert response.status_code == 400
    assert saved_messages(app) == []


def test_the_chat_form_carries_the_real_session_token(app, authenticated_client, people):
    page = authenticated_client.get("/chat/points-teacher").get_data(as_text=True)
    token = re.search(r'name="form_token" value="([^"]+)"', page).group(1)
    response = authenticated_client.post(
        "/chat/points-teacher", data={"text": "sent with the rendered token", "form_token": token}
    )
    assert response.status_code == 302
    assert len(saved_messages(app)) == 1


@pytest.mark.parametrize("name", ["test-user", "Nobody"], ids=["self", "unknown-person"])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_chat_with_yourself_or_a_stranger_is_404(authenticated_client, people, method, name):
    url = f"/chat/{name}"
    response = (post_form(authenticated_client, url, {"text": "hi"}) if method == "POST"
                else authenticated_client.get(url))
    assert response.status_code == 404


@pytest.mark.parametrize("viewer,other", [
    ("test-user", "points-teacher"),
    ("points-teacher", "test-user"),
], ids=["learner", "teacher"])
def test_lesson_only_chat_shows_in_messages_for_both(
    app, authenticated_client, people, viewer, other
):
    requested_lesson(app, authenticated_client, people)
    client = authenticated_client if viewer == "test-user" else signed_in_client(app, viewer)
    inbox = client.get("/messages").get_data(as_text=True)
    assert f"<h3>{other}</h3>" in inbox
    assert "Piano lesson: requested" in inbox


def test_inbox_previews_identify_the_latest_sender(app, authenticated_client, people):
    teacher = signed_in_client(app, "points-teacher")
    post_form(authenticated_client, "/chat/points-teacher", {"text": "older chat"})
    post_form(teacher, "/chat/test-user", {"text": "reply from teacher"})
    post_form(authenticated_client, "/chat/points-outsider", {"text": "newer chat"})

    page = authenticated_client.get("/messages").get_data(as_text=True)
    assert "You: newer chat" in page
    assert "points-teacher: reply from teacher" in page
    assert "older chat" not in page


def test_inbox_preview_is_shortened(app, authenticated_client, people):
    text = "A useful opening " + "x" * 300
    post_form(authenticated_client, "/chat/points-teacher", {"text": text})
    page = authenticated_client.get("/messages").get_data(as_text=True)
    assert "You: A useful opening" in page
    assert text not in page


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


@pytest.mark.parametrize("receiver,body", [
    ("learner", "to myself"),
    ("teacher", ""),
    ("teacher", "z" * (MAX_MESSAGE_LENGTH + 1)),
], ids=["self", "empty-body", "overlong-body"])
def test_the_database_itself_refuses_bad_messages(app, people, receiver, body):
    with app.app_context():
        db.session.add(Message(sender_id=people["learner"], receiver_id=people[receiver], body=body))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_chat_shows_country_local_time_and_bio(app, authenticated_client):
    with app.app_context():
        carmen = User(email="carmen@example.com", username="carmen", country_code="ES",
                      timezone="Europe/Madrid", bio="Graphic designer from Madrid.")
        carmen.set_password(PASSWORD)
        db.session.add(carmen)
        db.session.commit()
    page = authenticated_client.get("/chat/carmen").get_data(as_text=True)
    assert "Spain · " in page and "local time" in page
    assert "Graphic designer from Madrid." in page


def test_chat_without_profile_details_shows_just_the_name(app, authenticated_client):
    with app.app_context():
        other = User(email="plain@example.com", username="plain")
        other.set_password(PASSWORD)
        db.session.add(other)
        db.session.commit()
    page = authenticated_client.get("/chat/plain").get_data(as_text=True)
    assert "<h1>plain</h1>" in page
    assert 'class="person-meta"' not in page
    assert 'class="person-bio"' not in page
