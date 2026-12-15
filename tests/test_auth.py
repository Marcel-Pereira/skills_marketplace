import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest

from app import db
from app.models import SecurityQuestion, User


def test_signup_normalizes_account_fields_and_logs_user_in(client, app, user_data):
    response = client.post(
        "/signup",
        data={**user_data, "email": " Learner@Example.com ", "username": " learner "},
    )

    assert response.status_code == 302
    assert response.headers["Location"] == "/onboarding/learn"
    with app.app_context():
        user = db.session.execute(db.select(User)).scalar_one()
        assert user.email == "learner@example.com"
        assert user.username == "learner"
        assert user.password_hash != user_data["password"]
        assert user.check_password(user_data["password"])
        assert user.security_question_id == int(user_data["security_question_id"])
        assert user.security_answer_hash != user_data["security_answer"]
        assert user.check_security_answer(user_data["security_answer"])
        user_id = user.id

    with client.session_transaction() as session:
        assert session["_user_id"] == str(user_id)
    assert client.get("/onboarding/learn").status_code == 200


def test_signup_ignores_submitted_profile_fields(client, app, user_data):
    response = client.post(
        "/signup",
        data={
            **user_data,
            "bio": "Learning Flask",
            "country_code": "AR",
            "timezone": "America/Argentina/Buenos_Aires",
        },
    )

    assert response.status_code == 302
    with app.app_context():
        user = db.session.execute(db.select(User)).scalar_one()
        assert (user.bio, user.country_code, user.timezone) == (None, None, None)


@pytest.mark.parametrize("method,path", [
    ("GET", "/dashboard"),
    ("GET", "/onboarding/learn"),
    ("GET", "/onboarding/teach"),
    ("POST", "/onboarding/learn"),
    ("POST", "/onboarding/teach"),
    ("POST", "/logout"),
])
def test_protected_page_redirects_to_login(client, method, path):
    response = client.open(path, method=method)

    assert response.status_code == 302
    location = urlsplit(response.headers["Location"])
    assert location.path == "/login"
    assert parse_qs(location.query)["next"] == [path]


def test_logout_ends_authenticated_session(authenticated_client):
    response = authenticated_client.post("/logout", follow_redirects=True)

    assert response.status_code == 200
    assert response.request.path == "/login"
    assert b"You have been logged out." in response.data
    with authenticated_client.session_transaction() as session:
        assert "_user_id" not in session
    protected_page = authenticated_client.get("/dashboard")
    assert protected_page.status_code == 302
    assert urlsplit(protected_page.headers["Location"]).path == "/login"


@pytest.mark.parametrize("credentials", [
    {"username": "unknown-user", "password": "secret-password"},
    {"username": "test-user", "password": "wrong-password"},
    {"username": "TEST-USER", "password": "secret-password"},
    {"email": "test@example.com", "password": "secret-password"},
    {"username": "", "password": "secret-password"},
    {"username": "test-user", "password": ""},
])
def test_login_rejects_invalid_credentials(client, user_id, credentials):
    response = client.post("/login", data=credentials)

    assert response.status_code == 401
    assert b"Invalid email/username or password." in response.data
    with client.session_transaction() as session:
        assert "_user_id" not in session


def test_login_error_preserves_username_clears_password_and_does_not_persist(
    client, user_id, user_data
):
    response = client.post(
        "/login",
        data={"username": user_data["username"], "password": "wrong-password"},
    )

    assert response.status_code == 401
    page = response.get_data(as_text=True)
    message = "Invalid email/username or password."
    assert page.count(message) == 1
    assert f'value="{user_data["username"]}"' in page
    password_input = re.search(r'<input[^>]*name="password"[^>]*>', page).group()
    assert "value=" not in password_input
    assert "wrong-password" not in page

    fresh_login = client.get("/login")
    assert fresh_login.status_code == 200
    assert message not in fresh_login.get_data(as_text=True)


def test_login_trims_username(client, user_id, user_data):
    response = client.post(
        "/login",
        data={"username": f"  {user_data['username']}  ", "password": user_data["password"]},
    )

    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"
    with client.session_transaction() as session:
        assert session["_user_id"] == str(user_id)


@pytest.mark.parametrize("missing_field", ["email", "username", "password"])
def test_signup_requires_account_fields(client, app, user_data, missing_field):
    data = {key: value for key, value in user_data.items() if key != missing_field}
    response = client.post("/signup", data=data)

    assert response.status_code == 400
    assert b"Email, username, and password are required." in response.data
    with app.app_context():
        assert db.session.execute(db.select(User)).scalars().all() == []
    with client.session_transaction() as session:
        assert "_user_id" not in session


@pytest.mark.parametrize("duplicate_field", ["email", "username"])
def test_signup_rejects_duplicate_accounts(client, app, user_id, user_data, duplicate_field):
    data = {
        **user_data,
        "email": "another@example.com",
        "username": "another-user",
        "password": "another-password",
        "confirm_password": "another-password",
    }
    data[duplicate_field] = user_data[duplicate_field]

    response = client.post("/signup", data=data)

    assert response.status_code == 409
    assert b"That email or username is already registered." in response.data
    with app.app_context():
        assert db.session.execute(db.select(User.id)).scalars().all() == [user_id]
    with client.session_transaction() as session:
        assert "_user_id" not in session


def test_signup_rolls_back_when_another_account_wins_registration(
    client, app, user_data, monkeypatch
):
    commit = db.session.commit

    def commit_after_competing_registration():
        with app.app_context():
            competing_user = User(email=user_data["email"], username="first-registered")
            competing_user.set_password("winner-password")
            db.session.add(competing_user)
            commit()
        commit()

    # Keep this session alive after the request so the query also verifies rollback.
    with app.app_context():
        with monkeypatch.context() as patch:
            patch.setattr(db.session, "commit", commit_after_competing_registration)
            response = client.post("/signup", data=user_data)

        assert response.status_code == 409
        assert b"That email or username is already registered." in response.data
        users = db.session.execute(db.select(User)).scalars().all()
        assert [(user.email, user.username) for user in users] == [
            (user_data["email"], "first-registered")
        ]
        assert users[0].check_password("winner-password")
        assert not db.session.new
    with client.session_transaction() as session:
        assert "_user_id" not in session


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("path,destination", [
    ("/signup", "/onboarding/learn"),
    ("/login", "/dashboard"),
])
def test_account_pages_redirect_signed_in_users_without_changing_accounts(
    authenticated_client, app, user_id, user_data, method, path, destination
):
    response = authenticated_client.open(
        path,
        method=method,
        data={**user_data, "email": "new@example.com", "username": "new-user"},
    )

    assert response.status_code == 302
    assert response.headers["Location"] == destination
    with app.app_context():
        user = db.session.execute(db.select(User)).scalar_one()
        assert (user.id, user.email, user.username) == (
            user_id, user_data["email"], user_data["username"]
        )
    with authenticated_client.session_transaction() as session:
        assert session["_user_id"] == str(user_id)


@pytest.mark.parametrize("detected,expected", [
    ("Asia/Tokyo", "Asia/Tokyo"),
    ("Invalid/Timezone", None),
])
def test_signup_saves_only_valid_browser_timezone(client, app, user_data, detected, expected):
    response = client.post("/signup", data={**user_data, "browser_timezone": detected})

    assert response.status_code == 302
    with app.app_context():
        assert db.session.execute(db.select(User)).scalar_one().timezone == expected


@pytest.mark.parametrize("detected,expected", [
    ("Asia/Tokyo", "Asia/Tokyo"),
    ("Invalid/Timezone", None),
])
def test_login_saves_only_valid_browser_timezone(
    client, app, user_id, user_data, detected, expected
):
    response = client.post(
        "/login",
        data={
            "username": user_data["username"],
            "password": user_data["password"],
            "browser_timezone": detected,
        },
    )

    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(User, user_id).timezone == expected


def test_login_preserves_saved_timezone(client, app, user_id, user_data):
    with app.app_context():
        db.session.get(User, user_id).timezone = "America/Montevideo"
        db.session.commit()

    response = client.post(
        "/login",
        data={
            "username": user_data["username"],
            "password": user_data["password"],
            "browser_timezone": "Asia/Tokyo",
        },
    )

    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(User, user_id).timezone == "America/Montevideo"


@pytest.mark.parametrize("login_name", ["test@example.com", " Test@Example.com "])
def test_login_accepts_email_instead_of_username(client, user_id, login_name):
    response = client.post("/login", data={"username": login_name, "password": "secret-password"})

    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"
    with client.session_transaction() as session:
        assert session["_user_id"] == str(user_id)


def test_signup_rejects_passwords_that_do_not_match(client, app):
    response = client.post(
        "/signup",
        data={
            "email": "learner@example.com",
            "username": "learner",
            "password": "secret-password",
            "confirm_password": "secret-pasword",
        },
    )

    assert response.status_code == 400
    assert b"Passwords do not match." in response.data
    with app.app_context():
        assert db.session.execute(db.select(User)).scalars().all() == []
    with client.session_transaction() as session:
        assert "_user_id" not in session


def test_signup_offers_saved_security_questions_and_answer_field(client, app):
    response = client.get("/signup")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    select = re.search(
        r'<select\b[^>]*name="security_question_id"[^>]*>.*?</select>',
        page,
        re.DOTALL,
    )
    assert select is not None

    with app.app_context():
        questions = db.session.execute(
            db.select(SecurityQuestion).order_by(SecurityQuestion.id)
        ).scalars().all()
        option_ids = re.findall(r'<option\b[^>]*value="(\d+)"', select.group())
        assert set(option_ids) == {str(question.id) for question in questions}
        for question in questions:
            assert question.question in unescape(select.group())

    answer_input = re.search(r'<input\b[^>]*name="security_answer"[^>]*>', page)
    assert answer_input is not None


@pytest.mark.parametrize("missing_field", ["security_question_id", "security_answer"])
def test_signup_requires_recovery_fields(client, app, user_data, missing_field):
    data = {key: value for key, value in user_data.items() if key != missing_field}
    response = client.post("/signup", data=data)

    assert response.status_code == 400
    with app.app_context():
        assert db.session.execute(db.select(User)).scalars().all() == []
    with client.session_transaction() as session:
        assert "_user_id" not in session


@pytest.mark.parametrize("question_id", ["", "not-an-id", "999999"])
def test_signup_rejects_invalid_security_question(client, app, user_data, question_id):
    response = client.post(
        "/signup", data={**user_data, "security_question_id": question_id}
    )

    assert response.status_code == 400
    with app.app_context():
        assert db.session.execute(db.select(User)).scalars().all() == []
    with client.session_transaction() as session:
        assert "_user_id" not in session


@pytest.mark.parametrize("answer", ["", " \t\n ", "a" * 256, "ß" * 128])
def test_signup_rejects_invalid_security_answer(client, app, user_data, answer):
    response = client.post("/signup", data={**user_data, "security_answer": answer})

    assert response.status_code == 400
    with app.app_context():
        assert db.session.execute(db.select(User)).scalars().all() == []
    with client.session_transaction() as session:
        assert "_user_id" not in session


def test_signup_accepts_security_answer_at_length_limit(client, app, user_data):
    answer = "a" * 255
    response = client.post("/signup", data={**user_data, "security_answer": answer})

    assert response.status_code == 302
    with app.app_context():
        user = db.session.execute(db.select(User)).scalar_one()
        assert user.check_security_answer(answer)


def test_signup_keeps_question_and_clears_secrets_after_error(client, user_data):
    answer = "private recovery answer 8294"
    response = client.post(
        "/signup",
        data={
            **user_data,
            "confirm_password": "different-password",
            "security_answer": answer,
        },
    )

    assert response.status_code == 400
    page = response.get_data(as_text=True)
    assert re.search(
        rf'<option\b(?=[^>]*\bvalue="{user_data["security_question_id"]}")'
        r'(?=[^>]*\bselected\b)[^>]*>',
        page,
    )
    assert f'value="{user_data["username"]}"' in page
    assert f'value="{user_data["email"]}"' in page
    assert answer not in page
    assert user_data["password"] not in page
    assert "different-password" not in page
    for name in ["security_answer", "password", "confirm_password"]:
        input_tag = re.search(rf'<input\b[^>]*name="{name}"[^>]*>', page).group()
        assert "value=" not in input_tag
