import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest

from app import db
from app.models import SecurityQuestion, User


@pytest.mark.parametrize("profile_fields", [
    {},
    {
        "bio": "Learning Flask",
        "country_code": "ar",
        "timezone": "America/Argentina/Buenos_Aires",
    },
])
def test_signup_uses_account_fields_hashes_password_and_logs_user_in(
    client, app, user_data, profile_fields
):
    response = client.post(
        "/signup",
        data={
            **user_data,
            "email": " Learner@Example.com ",
            "username": " learner ",
            "password": "secret-password",
            "confirm_password": "secret-password",
            **profile_fields,
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert response.request.path == "/onboarding/learn"
    assert b"What do you want to learn?" in response.data

    with app.app_context():
        user = db.session.execute(db.select(User)).scalar_one()
        assert user.email == "learner@example.com"
        assert user.username == "learner"
        assert user.bio is None
        assert user.country_code is None
        assert user.timezone is None
        assert user.password_hash != "secret-password"
        assert user.check_password("secret-password")
        assert user.security_question_id == int(user_data["security_question_id"])
        assert user.security_question.id == user.security_question_id
        assert user.security_question.question
        assert user.security_answer_hash != user_data["security_answer"]
        assert user.check_security_answer(user_data["security_answer"])
        user_id = user.id

    with client.session_transaction() as session:
        assert session["_user_id"] == str(user_id)


@pytest.mark.parametrize("method,path", [
    ("GET", "/dashboard"),
    ("GET", "/dashboard?mode=sharer"),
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


def test_user_can_log_out_and_log_back_in(authenticated_client, user_id, user_data):
    client = authenticated_client
    response = client.post("/logout", follow_redirects=True)
    assert response.status_code == 200
    assert response.request.path == "/login"
    assert b"You have been logged out." in response.data

    with client.session_transaction() as session:
        assert "_user_id" not in session

    protected_page = client.get("/dashboard")
    assert protected_page.status_code == 302
    assert urlsplit(protected_page.headers["Location"]).path == "/login"

    response = client.post(
        "/login",
        data={"username": user_data["username"], "password": user_data["password"]},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert response.request.path == "/dashboard"
    assert b"Find someone to learn from" in response.data
    with client.session_transaction() as session:
        assert session["_user_id"] == str(user_id)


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


def test_login_error_stays_inside_form_and_clears_on_fresh_get(client, user_id, user_data):
    response = client.post(
        "/login",
        data={"username": user_data["username"], "password": "wrong-password"},
    )

    assert response.status_code == 401
    page = response.get_data(as_text=True)
    message = "Invalid email/username or password."
    assert page.count(message) == 1
    assert 'class="flash' not in page

    card = page.split('<div class="box">', 1)[1].split("</div>", 1)[0]
    form = card.split("<form ", 1)[1].split("</form>", 1)[0]
    assert message in form
    assert form.index('name="password"') < form.index(message) < form.index('<button type="submit">')
    assert f'value="{user_data["username"]}"' in form
    password_input = re.search(r'<input[^>]*name="password"[^>]*>', form).group()
    assert "value=" not in password_input
    assert "wrong-password" not in page

    fresh_login = client.get("/login")
    assert fresh_login.status_code == 200
    assert message not in fresh_login.get_data(as_text=True)
    assert b'class="form-error"' not in fresh_login.data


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


def test_login_and_signup_preserve_existing_profile_data(client, app, user_id, user_data):
    with app.app_context():
        user = db.session.get(User, user_id)
        user.bio = "Learning Flask"
        user.country_code = "AR"
        user.timezone = "America/Argentina/Buenos_Aires"
        db.session.commit()

    login = client.post(
        "/login",
        data={"username": user_data["username"], "password": user_data["password"]},
    )
    assert login.status_code == 302
    client.post("/logout")

    signup = client.post(
        "/signup",
        data={
            **user_data,
            "username": "new-user",
            "email": "new@example.com",
            "password": "new-password",
            "confirm_password": "new-password",
        },
    )
    assert signup.status_code == 302

    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.bio == "Learning Flask"
        assert user.country_code == "AR"
        assert user.timezone == "America/Argentina/Buenos_Aires"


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


def test_signup_offers_five_saved_security_questions(client, app):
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
        assert len(questions) == 5
        option_ids = re.findall(r'<option\b[^>]*value="(\d+)"', select.group())
        assert set(option_ids) == {str(question.id) for question in questions}
        for question in questions:
            assert question.question in unescape(select.group())

    answer_input = re.search(r'<input\b[^>]*name="security_answer"[^>]*>', page)
    assert answer_input is not None
    assert 'maxlength="255"' in answer_input.group()
    assert "required" in answer_input.group()
    assert select.end() < answer_input.start()


@pytest.mark.parametrize("missing_field", ["security_question_id", "security_answer"])
def test_signup_requires_recovery_fields(client, app, user_data, missing_field):
    data = {key: value for key, value in user_data.items() if key != missing_field}
    response = client.post("/signup", data=data)

    assert response.status_code == 400
    with app.app_context():
        assert db.session.execute(db.select(User)).scalars().all() == []
    with client.session_transaction() as session:
        assert "_user_id" not in session


@pytest.mark.parametrize("question_id", ["", "not-an-id", "0", "-1", "999999", "1.5"])
def test_signup_rejects_invalid_security_question(client, app, user_data, question_id):
    response = client.post(
        "/signup", data={**user_data, "security_question_id": question_id}
    )

    assert response.status_code == 400
    with app.app_context():
        assert db.session.execute(db.select(User)).scalars().all() == []
    with client.session_transaction() as session:
        assert "_user_id" not in session


@pytest.mark.parametrize("answer", ["", " \t\n ", "a" * 256])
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


def test_signup_normalizes_and_individually_salts_security_answers(client, app, user_data):
    answer = "  Straße  Dogs  "
    first = client.post("/signup", data={**user_data, "security_answer": answer})
    second = app.test_client().post(
        "/signup",
        data={
            **user_data,
            "username": "second-user",
            "email": "second@example.com",
            "security_answer": answer,
        },
    )
    assert first.status_code == second.status_code == 302

    with app.app_context():
        users = db.session.execute(db.select(User).order_by(User.id)).scalars().all()
        assert len(users) == 2
        assert users[0].security_answer_hash != users[1].security_answer_hash
        for user in users:
            assert user.security_answer_hash not in (answer, "strasse  dogs")
            assert user.check_security_answer("STRASSE  DOGS")
            assert user.check_security_answer("  strasse  dogs  ")
            assert not user.check_security_answer("strasse dogs")
