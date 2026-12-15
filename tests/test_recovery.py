"""Password recovery must require an answer and a current, short-lived grant."""
from html.parser import HTMLParser

import pytest
from werkzeug.security import generate_password_hash

from app import db
from app.models import SecurityQuestion, User


class FormParser(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.inputs = {}
        self.text = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("name"):
            self.inputs[attrs["name"]] = attrs.get("value", "")

    def handle_data(self, data):
        self.text.append(data)


def lookup(client, username, **request_kwargs):
    page = client.get("/forgot-password", **request_kwargs)
    assert page.status_code == 200
    return client.post("/forgot-password", data={
        "action": "lookup", "username": username,
    }, **request_kwargs)


def verify(client, account, answer=None, **extra_fields):
    page = lookup(client, account["username"])
    assert page.status_code == 200
    return client.post("/forgot-password", data={
        "action": "verify",
        "security_answer": account["answer"] if answer is None else answer,
        **extra_fields,
    })


def grant(client, account):
    response = verify(client, account)
    assert response.status_code == 302
    assert response.headers["Location"] == "/reset-password"
    return response


def change_password(client, password="replacement-password", confirmation=None, **extra_fields):
    page = client.get("/reset-password")
    assert page.status_code == 200
    return client.post("/reset-password", data={
        "password": password,
        "confirm_password": password if confirmation is None else confirmation,
        **extra_fields,
    })


@pytest.fixture
def recovery_account(app, user_id, user_data):
    """Save a security answer and return the account details for recovery tests."""
    with app.app_context():
        question = db.session.execute(
            db.select(SecurityQuestion).order_by(SecurityQuestion.id)
        ).scalars().first()
        user = db.session.get(User, user_id)
        user.security_question_id = question.id
        user.set_security_answer("Amber River")
        db.session.commit()
        return {
            "id": user.id,
            "username": user.username,
            "answer": "Amber River",
            "question": question.question,
            "password": user_data["password"],
            "password_hash": user.password_hash,
            "answer_hash": user.security_answer_hash,
        }


def test_login_links_to_recovery_and_username_loads_the_saved_question(client, recovery_account):
    login_page = client.get("/login")
    assert b'href="/forgot-password"' in login_page.data
    page = lookup(client, f"  {recovery_account['username']}  ")
    assert page.status_code == 200
    assert recovery_account["question"] in page.get_data(as_text=True)
    assert "security_answer" in FormParser(page.get_data(as_text=True)).inputs
    with client.session_transaction() as session:
        assert "_user_id" not in session
        assert "password_reset" not in session


def test_successful_reset_changes_password_clears_recovery_and_requires_login(client, app, recovery_account):
    verified = verify(client, recovery_account, answer="  aMbEr rIvEr  ")
    assert verified.status_code == 302
    assert verified.headers["Location"] == "/reset-password"
    with client.session_transaction() as session:
        assert "_user_id" not in session
        saved_session = repr(dict(session))
        for secret in (recovery_account["answer"], recovery_account["answer_hash"],
                       recovery_account["password"], recovery_account["password_hash"]):
            assert secret not in saved_session

    response = change_password(client)
    assert response.status_code == 302
    assert response.headers["Location"] == "/login"
    with client.session_transaction() as session:
        assert "_user_id" not in session
        assert "password_reset" not in session
        assert not any(key.startswith("recovery_") for key in session)

    with app.app_context():
        user = db.session.get(User, recovery_account["id"])
        assert user.check_password("replacement-password")
        assert not user.check_password(recovery_account["password"])
        assert user.security_answer_hash == recovery_account["answer_hash"]
        assert user.check_security_answer(recovery_account["answer"])

    old_login = client.post("/login", data={
        "username": recovery_account["username"], "password": recovery_account["password"],
    })
    assert old_login.status_code == 401
    new_login = client.post("/login", data={
        "username": recovery_account["username"], "password": "replacement-password",
    })
    assert new_login.status_code == 302
    assert new_login.headers["Location"] == "/dashboard"


@pytest.mark.parametrize("answer", ["wrong-private-answer", "Amber  River"])
def test_wrong_answer_cannot_grant_access_and_is_not_echoed(client, app, recovery_account, answer):
    response = verify(client, recovery_account, answer=answer)
    assert response.status_code == 401
    assert answer not in response.get_data(as_text=True)
    with client.session_transaction() as session:
        assert "password_reset" not in session
        assert "_user_id" not in session
    assert client.get("/reset-password").status_code == 302
    with app.app_context():
        assert db.session.get(User, recovery_account["id"]).password_hash == recovery_account["password_hash"]


def test_unknown_and_legacy_accounts_have_the_same_recovery_failure(client, user_id, user_data):
    legacy = lookup(client, user_data["username"])
    unknown = lookup(client, "not-a-registered-account")
    assert legacy.status_code == unknown.status_code == 401
    legacy_text = " ".join(FormParser(legacy.get_data(as_text=True)).text)
    unknown_text = " ".join(FormParser(unknown.get_data(as_text=True)).text)
    assert legacy_text == unknown_text
    with client.session_transaction() as session:
        assert "password_reset" not in session
        assert "recovery_user_id" not in session


@pytest.mark.parametrize("username", ["TEST-USER", "test@example.com"])
def test_recovery_requires_the_case_sensitive_username(client, recovery_account, username):
    response = lookup(client, username)
    assert response.status_code == 401


@pytest.mark.parametrize("path", ["/forgot-password", "/reset-password"])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_authenticated_users_are_redirected_to_the_dashboard(authenticated_client, path, method):
    response = authenticated_client.open(path, method=method)
    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"


@pytest.mark.parametrize("username", ["  ", "x" * 51], ids=["blank", "too-long"])
def test_invalid_usernames_cannot_start_recovery(client, username):
    response = client.post("/forgot-password", data={"action": "lookup", "username": username})
    assert response.status_code == 400
    with client.session_transaction() as session:
        assert "recovery_user_id" not in session
        assert "password_reset" not in session


@pytest.mark.parametrize("answer", [" \t ", "a" * 256], ids=["blank", "too-long"])
def test_invalid_answers_cannot_grant_a_reset(client, recovery_account, answer):
    response = verify(client, recovery_account, answer=answer)
    assert response.status_code == 400
    if answer.strip():
        assert answer not in response.get_data(as_text=True)
    with client.session_transaction() as session:
        assert "password_reset" not in session
    assert client.get("/reset-password").status_code == 302


@pytest.mark.parametrize("data", [{}, {"action": "unsupported"}], ids=["missing", "unsupported"])
def test_recovery_requires_a_known_action(client, data):
    response = client.post("/forgot-password", data=data)
    assert response.status_code == 400
    with client.session_transaction() as session:
        assert "password_reset" not in session


@pytest.mark.parametrize("lost", ["security_question_id", "security_answer_hash", "account"])
def test_pending_recovery_fails_when_the_account_becomes_unavailable(client, app, recovery_account, lost):
    assert lookup(client, recovery_account["username"]).status_code == 200
    with app.app_context():
        user = db.session.get(User, recovery_account["id"])
        if lost == "account":
            db.session.delete(user)
        else:
            setattr(user, lost, None)
        db.session.commit()

    response = client.post("/forgot-password", data={
        "action": "verify", "security_answer": recovery_account["answer"],
    })
    assert response.status_code == 401
    with client.session_transaction() as session:
        assert "password_reset" not in session
    assert lookup(client, recovery_account["username"]).status_code == 401


def test_verification_without_a_pending_account_cannot_create_a_grant(client):
    response = client.post("/forgot-password", data={
        "action": "verify", "security_answer": "anything",
    })
    assert response.status_code == 401
    with client.session_transaction() as session:
        assert "password_reset" not in session


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_reset_page_cannot_be_used_without_a_grant(client, method):
    response = client.open("/reset-password", method=method, data={
        "password": "bypass-password", "confirm_password": "bypass-password",
    })
    assert response.status_code == 302
    assert response.headers["Location"] == "/forgot-password"


@pytest.mark.parametrize("field,value", [
    pytest.param("verified_at", 999_399, id="expired"),
    pytest.param("verified_at", 1_000_001, id="future"),
    pytest.param("verified_at", "not-a-time", id="malformed-time"),
    pytest.param("user_id", "1", id="malformed-user-id"),
    pytest.param("user_id", 999999, id="missing-user"),
    pytest.param("password_state", "0" * 64, id="wrong-fingerprint"),
    pytest.param("password_state", None, id="non-string-fingerprint"),
    pytest.param("password_state", "short", id="short-fingerprint"),
    pytest.param("password_state", "é" * 64, id="non-ascii-fingerprint"),
])
def test_invalid_grants_are_rejected_on_get_and_post(client, app, recovery_account, monkeypatch, field, value):
    monkeypatch.setattr("app.recovery.time.time", lambda: 1_000_000)
    grant(client, recovery_account)
    with client.session_transaction() as session:
        session["password_reset"] = {**session["password_reset"], field: value}
    cookie = client.get_cookie("session").value

    for method in ("GET", "POST"):
        client.set_cookie("session", cookie)
        response = client.open("/reset-password", method=method, data={
            "password": "bypass-password", "confirm_password": "bypass-password",
        })
        assert response.status_code == 302
        assert response.headers["Location"] == "/forgot-password"

    with app.app_context():
        assert db.session.get(User, recovery_account["id"]).password_hash == recovery_account["password_hash"]


@pytest.mark.parametrize("age", [0, 600], ids=["just-verified", "last-valid-second"])
def test_grants_are_valid_at_both_time_boundaries(client, recovery_account, monkeypatch, age):
    monkeypatch.setattr("app.recovery.time.time", lambda: 1_000_000)
    grant(client, recovery_account)
    monkeypatch.setattr("app.recovery.time.time", lambda: 1_000_000 + age)
    response = client.get("/reset-password")
    assert response.status_code == 200
    assert "password" in FormParser(response.get_data(as_text=True)).inputs


def test_tampering_with_the_session_cookie_cannot_grant_reset_permission(client, recovery_account):
    grant(client, recovery_account)
    payload, signature = client.get_cookie("session").value.rsplit(".", 1)
    changed_first_character = "A" if signature[0] != "A" else "B"
    client.set_cookie("session", payload + "." + changed_first_character + signature[1:])
    response = client.get("/reset-password")
    assert response.status_code == 302
    assert response.headers["Location"] == "/forgot-password"


@pytest.mark.parametrize("password,confirmation", [("", ""), ("private-new-password", "different-confirmation")])
def test_password_validation_preserves_the_original_grant_expiry(client, app, recovery_account, password, confirmation):
    grant(client, recovery_account)
    with client.session_transaction() as session:
        permission = dict(session["password_reset"])
        permission["verified_at"] -= 30
        session["password_reset"] = permission
    response = change_password(client, password, confirmation)
    assert response.status_code == 400
    for secret in (password, confirmation):
        if secret:
            assert secret not in response.get_data(as_text=True)
    with client.session_transaction() as session:
        assert session["password_reset"]["verified_at"] == permission["verified_at"]
    with app.app_context():
        assert db.session.get(User, recovery_account["id"]).password_hash == recovery_account["password_hash"]


@pytest.mark.parametrize("same_password", [False, True])
def test_a_successful_reset_invalidates_a_copied_grant_even_for_the_same_password(client, app, recovery_account, same_password):
    grant(client, recovery_account)
    old_cookie = client.get_cookie("session").value
    password = recovery_account["password"] if same_password else "replacement-password"
    response = change_password(client, password)
    assert response.status_code == 302
    with app.app_context():
        user = db.session.get(User, recovery_account["id"])
        assert user.password_hash != recovery_account["password_hash"]
        assert user.check_password(password)

    client.set_cookie("session", old_cookie)
    rejected = client.get("/reset-password")
    assert rejected.status_code == 302
    assert rejected.headers["Location"] == "/forgot-password"


def test_reset_invalidates_another_previously_verified_browser(client, app, recovery_account):
    other_browser = app.test_client()
    grant(client, recovery_account)
    grant(other_browser, recovery_account)
    assert change_password(client).status_code == 302
    response = other_browser.get("/reset-password")
    assert response.status_code == 302
    assert response.headers["Location"] == "/forgot-password"


def test_password_changed_during_reset_cannot_be_overwritten(client, app, recovery_account, monkeypatch):
    """Simulate another request saving a password after grant validation."""
    grant(client, recovery_account)
    intervening_hash = generate_password_hash("saved-by-another-request")

    def change_password_while_hashing(password):
        db.session.execute(
            db.update(User).where(User.id == recovery_account["id"])
            .values(password_hash=intervening_hash)
        )
        db.session.commit()
        return generate_password_hash(password)

    monkeypatch.setattr("app.recovery.generate_password_hash", change_password_while_hashing)
    response = change_password(client)
    assert response.status_code == 302
    assert response.headers["Location"] == "/forgot-password"
    with app.app_context():
        user = db.session.get(User, recovery_account["id"])
        assert user.check_password("saved-by-another-request")
        assert not user.check_password("replacement-password")


def test_posted_account_fields_cannot_change_the_verified_reset_target(client, app, recovery_account):
    with app.app_context():
        other = User(email="other@example.com", username="other-person")
        other.set_password("other-person-password")
        db.session.add(other)
        db.session.commit()
        other_id = other.id
    response = verify(client, recovery_account, user_id=other_id, username="other-person", security_question_id=999)
    assert response.status_code == 302
    assert change_password(client, user_id=other_id, username="other-person").status_code == 302
    with app.app_context():
        assert db.session.get(User, recovery_account["id"]).check_password("replacement-password")
        assert db.session.get(User, other_id).check_password("other-person-password")


def test_starting_a_new_recovery_clears_previous_permission(client, recovery_account):
    grant(client, recovery_account)
    page = client.get("/forgot-password")
    assert page.status_code == 200
    with client.session_transaction() as session:
        assert "password_reset" not in session
        assert "recovery_user_id" not in session
    assert client.get("/reset-password").status_code == 302


@pytest.mark.parametrize("username,status", [("test-user", 200), ("unknown-account", 401), ("", 400)])
def test_posting_a_new_lookup_revokes_the_previous_grant(client, recovery_account, username, status):
    grant(client, recovery_account)
    response = client.post("/forgot-password", data={"action": "lookup", "username": username})
    assert response.status_code == status
    with client.session_transaction() as session:
        assert "password_reset" not in session
    rejected = client.get("/reset-password")
    assert rejected.status_code == 302
    assert rejected.headers["Location"] == "/forgot-password"
