"""Message service validation and recovery from a failed database write."""
import pytest
from sqlalchemy.exc import IntegrityError

from app import db
from app.messaging import send_message
from app.models import Message


@pytest.mark.parametrize("recipient,error", [
    ("self", "send a message to yourself"),
    ("missing", "person does not exist"),
])
def test_invalid_recipients_do_not_save_messages(app, people, recipient, error):
    recipient_id = people["learner"] if recipient == "self" else 999999
    with app.app_context():
        with pytest.raises(ValueError, match=error):
            send_message(people["learner"], recipient_id, "Must not be saved")
        assert Message.query.count() == 0


def test_a_failed_write_rolls_back_and_the_next_message_can_be_sent(app, people):
    with app.app_context():
        with pytest.raises(IntegrityError):
            send_message(None, people["teacher"], "Invalid sender")
        send_message(people["learner"], people["teacher"], "  First line\nSecond line  ")
        assert [message.body for message in Message.query.all()] == ["First line\nSecond line"]
