"""Form protection shared by every page that changes data.

Each signed-in browser session gets one random token. Pages put it in a hidden field of
their POST forms, and the server only accepts a POST that sends the same token back. A
page on another website cannot read our session, so it cannot forge such a form
(this is the usual defence against cross-site request forgery, "CSRF").
"""
from secrets import compare_digest, token_urlsafe

from flask import abort, request, session

FORM_TOKEN_KEY = "form_token"  # used both as the session key and as the form field name


def get_form_token():
    """Return this session's form token, creating it the first time a page needs one.

    Registered as the template function ``form_token()`` in create_app, so it is only
    called (and the session cookie only changed) by pages that really contain a form.
    """
    if FORM_TOKEN_KEY not in session:
        session[FORM_TOKEN_KEY] = token_urlsafe(32)
    return session[FORM_TOKEN_KEY]


def require_form_token():
    """Stop the request with a 400 error unless the submitted form carries the token."""
    expected = session.get(FORM_TOKEN_KEY, "")
    supplied = request.form.get(FORM_TOKEN_KEY, "")
    # compare_digest takes the same time however many characters match, which avoids
    # leaking the token through response timing.
    if not expected or not compare_digest(expected.encode(), supplied.encode()):
        abort(400, description="Open the page again and try the form once more.")
