"""Application configuration, private response caching, and error responses."""
import pytest

from app import create_app, db


@pytest.fixture
def app_factory():
    instances = []

    def make(config=None):
        instance = create_app(config)
        instances.append(instance)
        return instance

    yield make
    for instance in instances:
        with instance.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()


def test_environment_configures_an_app_without_test_overrides(monkeypatch, app_factory):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("SECRET_KEY", "environment-session-secret")
    instance = app_factory()
    assert instance.config["SECRET_KEY"] == "environment-session-secret"
    assert instance.config["SQLALCHEMY_DATABASE_URI"] == "sqlite:///:memory:"


def test_explicit_configuration_overrides_the_environment(monkeypatch, tmp_path, app_factory):
    ambient_database = tmp_path / "must-not-be-opened.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{ambient_database}")
    monkeypatch.setenv("SECRET_KEY", "environment-secret")
    instance = app_factory({
        "TESTING": True, "SECRET_KEY": "explicit-secret",
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
    })
    assert instance.config["SECRET_KEY"] == "explicit-secret"
    assert instance.config["SQLALCHEMY_DATABASE_URI"] == "sqlite:///:memory:"
    assert not ambient_database.exists()


def test_public_pages_are_not_forced_out_of_the_browser_cache(client):
    response = client.get("/login")
    assert response.status_code == 200
    assert "no-store" not in response.headers.get("Cache-Control", "")


@pytest.mark.parametrize("path,private", [
    ("/dashboard", True),
    ("/static/css/base.css", False),
])
def test_cache_policy_distinguishes_private_pages_and_static_assets(
    authenticated_client, path, private
):
    response = authenticated_client.get(path)
    assert response.status_code == 200
    assert ("no-store" in response.headers.get("Cache-Control", "")) is private


def test_lesson_request_form_can_be_restored_from_browser_history(authenticated_client, people):
    response = authenticated_client.get(f"/lessons/request/{people['teacher']}")
    assert response.status_code == 200
    assert "no-store" not in response.headers.get("Cache-Control", "")


@pytest.mark.parametrize("path,status", [
    ("/does-not-exist", 404),
    ("/lessons/1/accept", 405),
])
def test_invalid_addresses_render_a_friendly_error(authenticated_client, path, status):
    response = authenticated_client.get(path)
    assert response.status_code == status
    assert "Page not found" in response.get_data(as_text=True)
