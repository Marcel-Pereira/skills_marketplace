"""Onboarding shows the same menu as the other signed-in pages."""


def test_onboarding_shows_the_signed_in_menu(authenticated_client, catalog):
    page = authenticated_client.get("/onboarding/learn").get_data(as_text=True)
    assert "Sign out" in page
    assert '<a class="brand" href="/dashboard">' in page
