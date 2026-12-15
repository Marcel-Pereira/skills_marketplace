"""Credential validation and atomic account changes through the profile form."""
from types import SimpleNamespace

import pytest

from app import db
from app.models import SecurityQuestion, User
from app.profile_forms import validate_profile_account


@pytest.fixture
def account(app, user_id):
    """Save a recovery answer and bio so the test can check what an edit changes."""
    with app.app_context():
        user = db.session.get(User, user_id)
        user.security_question = SecurityQuestion.query.order_by(SecurityQuestion.id).first()
        user.set_security_answer("Original answer")
        user.bio = "Original bio"
        db.session.commit()
        return {
            "id": user.id,
            "question_id": user.security_question_id,
            "password_hash": user.password_hash,
            "answer_hash": user.security_answer_hash,
        }


@pytest.mark.parametrize("password,confirmation", [
    ("new password", ""),
    ("", "new password"),
    ("new password", "different password"),
])
def test_password_validation_rejects_incomplete_or_mismatched_pairs(password, confirmation):
    user = SimpleNamespace(security_question_id=1)
    _, changes, errors = validate_profile_account(
        {"password": password, "confirm_password": confirmation}, user, []
    )
    assert "password" in errors
    assert "password" not in changes


@pytest.mark.parametrize("question_id,answer,error_field", [
    ("invalid", "New answer", "security_question_id"),
    ("999", "New answer", "security_question_id"),
    ("2", "", "security_answer"),
    ("2", " \t ", "security_answer"),
    ("", "New answer", "security_question_id"),
])
def test_recovery_validation_rejects_unusable_question_answer_pairs(
    question_id, answer, error_field
):
    user = SimpleNamespace(security_question_id=1)
    questions = [SimpleNamespace(id=1), SimpleNamespace(id=2)]
    values, changes, errors = validate_profile_account(
        {"security_question_id": question_id, "security_answer": answer}, user, questions
    )
    assert error_field in errors
    assert "security_question" not in changes
    assert values["security_question_id"] == question_id
    assert user.security_question_id == 1


@pytest.mark.parametrize("answer", ["a" * 256, "ß" * 128])
def test_recovery_answer_limit_applies_before_and_after_normalization(answer):
    _, changes, errors = validate_profile_account(
        {"security_question_id": "2", "security_answer": answer},
        SimpleNamespace(security_question_id=1),
        [SimpleNamespace(id=1), SimpleNamespace(id=2)],
    )
    assert "security_answer" in errors
    assert "security_answer" not in changes


def test_profile_password_change_replaces_only_the_password(
    app, authenticated_client, account
):
    response = authenticated_client.post("/profile", data={
        "section": "details", "password": "replacement-password",
        "confirm_password": "replacement-password",
    })
    assert response.status_code == 302
    with app.app_context():
        user = db.session.get(User, account["id"])
        assert user.check_password("replacement-password")
        assert not user.check_password("secret-password")
        assert user.security_answer_hash == account["answer_hash"]
        assert user.bio == "Original bio"


def test_profile_recovery_change_saves_the_selected_question_and_hashed_answer(
    app, authenticated_client, account
):
    with app.app_context():
        question_id = SecurityQuestion.query.filter(
            SecurityQuestion.id != account["question_id"]
        ).first().id
    response = authenticated_client.post("/profile", data={
        "section": "details", "security_question_id": str(question_id),
        "security_answer": "  New private ANSWER  ",
    })
    assert response.status_code == 302
    with app.app_context():
        user = db.session.get(User, account["id"])
        assert user.security_question_id == question_id
        assert user.check_security_answer("new private answer")
        assert not user.check_security_answer("Original answer")
        assert user.security_answer_hash != "  New private ANSWER  "
        assert user.password_hash == account["password_hash"]


def test_blank_optional_credentials_preserve_existing_hashes(
    app, authenticated_client, account
):
    response = authenticated_client.post("/profile", data={
        "section": "details", "security_question_id": str(account["question_id"]),
        "security_answer": "", "password": "", "confirm_password": "",
    })
    assert response.status_code == 302
    with app.app_context():
        user = db.session.get(User, account["id"])
        assert user.password_hash == account["password_hash"]
        assert user.security_answer_hash == account["answer_hash"]


def test_invalid_credentials_prevent_partial_profile_updates_and_do_not_echo_secrets(
    app, authenticated_client, account
):
    response = authenticated_client.post("/profile", data={
        "section": "details", "bio": "Must not be saved",
        "password": "private-new-password", "confirm_password": "does-not-match",
        "security_question_id": str(account["question_id"]),
    })
    assert response.status_code == 400
    assert "private-new-password" not in response.get_data(as_text=True)
    assert "does-not-match" not in response.get_data(as_text=True)
    with app.app_context():
        user = db.session.get(User, account["id"])
        assert user.bio == "Original bio"
        assert user.password_hash == account["password_hash"]


def test_profile_details_rollback_all_fields_when_saving_fails(
    app, authenticated_client, account, monkeypatch
):
    def failing_commit():
        db.session.flush()
        raise RuntimeError("database unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(db.session, "commit", failing_commit)
        with pytest.raises(RuntimeError, match="database unavailable"):
            authenticated_client.post("/profile", data={
                "section": "details", "bio": "Must roll back",
                "password": "replacement", "confirm_password": "replacement",
            })
    with app.app_context():
        user = db.session.get(User, account["id"])
        assert user.bio == "Original bio"
        assert user.password_hash == account["password_hash"]
        user.bio = "A later save works"
        db.session.commit()
