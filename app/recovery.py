"""Security-question recovery with short-lived permission in Flask's signed session."""
import hashlib
import hmac
import time

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user
from werkzeug.security import generate_password_hash

from app import db
from app.models import User, normalize_string


recovery = Blueprint("recovery", __name__)
RESET_PERMISSION_SECONDS = 600
RECOVERY_UNAVAILABLE = "Account recovery is unavailable for those details."


def reset_fingerprint(user):
    """
    Identify the current password hash so that once the password
    is reset, the same fingerprint cannot be used to reset again.
    Flask signs the containing session.
    """
    password_hash_bytes = user.password_hash.encode("utf-8")
    return hashlib.sha256(password_hash_bytes).hexdigest()


def clear_recovery_state():
    """Clears the recovery state info from session cookie"""
    for key in ("recovery_user_id", "password_reset"):
        session.pop(key, None)


def pending_user():
    """Retrieves the user requesting password reset"""
    user_id = session.get("recovery_user_id")
    user = db.session.get(User, user_id) if type(user_id) is int else None
    if user and user.security_question is not None and user.security_answer_hash:
        return user
    return None


def permitted_reset_user():
    """
    Retrieves the user whose password (the security question has already been 
    correctly answered) will be reset. The user is only returned after 
    verifying that the security question was verified less than 10 mins ago
    and the password has not been changed since then 
    """
    permission = session.get("password_reset")
    if not isinstance(permission, dict):
        return None
    user_id = permission.get("user_id")
    verified_at = permission.get("verified_at")
    fingerprint = permission.get("password_state")
    if type(user_id) is not int or type(verified_at) not in (int, float): # Check correct types
        return None
    if not 0 <= time.time() - verified_at <= RESET_PERMISSION_SECONDS: # Check verification time within 10 mins
        return None
    if not isinstance(fingerprint, str) or len(fingerprint) != 64 or not fingerprint.isascii(): # Check fingerprint
        return None
    user = db.session.get(User, user_id)
    # Compare the reset fingerprint from the request cookie to the current user password fingerprint
    if user is not None and hmac.compare_digest(fingerprint, reset_fingerprint(user)):
        return user
    return None


def forgot_page(error=None, status=200):
    """Helper to render the `forgot_password` page"""
    return render_template(
        "forgot_password.html", recovery_user=pending_user(),
        recovery_error=error,
    ), status


def reset_page(error=None, status=200):
    """Helper to render the `reset_password` page"""
    return render_template("reset_password.html", recovery_error=error), status


def restart_recovery():
    """Helper to restart the password recovery process"""
    clear_recovery_state()
    flash("Please verify your security answer again to reset your password.", "error")
    return redirect(url_for("recovery.forgot_password"))


@recovery.before_request
def redirect_authenticated_users():
    """Authenticated cannot access the password recovery pages"""
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))


@recovery.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "GET":
        clear_recovery_state()
        return forgot_page()

    action = request.form.get("action")
    if action == "lookup":
        # Starting another lookup discards permission for any previous account.
        clear_recovery_state()
        username = request.form.get("username", "").strip()
        if not username or len(username) > 50:
            return forgot_page("Enter your username.", 400)
        user = User.query.filter_by(username=username).first()
        if user is None or user.security_question is None or not user.security_answer_hash:
            return forgot_page(RECOVERY_UNAVAILABLE, 401)
        session["recovery_user_id"] = user.id
        return forgot_page()

    if action == "verify":
        user = pending_user()
        answer = request.form.get("security_answer", "")
        if user is None:
            return forgot_page(RECOVERY_UNAVAILABLE, 401)
        if not normalize_string(answer) or len(answer) > 255:
            return forgot_page("Enter your security answer (255 characters or fewer).", 400)
        if not user.check_security_answer(answer):
            return forgot_page("Unable to verify your security answer.", 401)
        clear_recovery_state()
        session["password_reset"] = {
            "user_id": user.id,
            "verified_at": int(time.time()),
            "password_state": reset_fingerprint(user),
        }
        return redirect(url_for("recovery.reset_password"))

    return forgot_page("Choose an account to recover first.", 400)


@recovery.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    user = permitted_reset_user()
    if user is None:
        return restart_recovery()
    if request.method == "GET":
        return reset_page()

    password = request.form.get("password", "")
    confirmation = request.form.get("confirm_password", "")
    if not password:
        return reset_page("Enter a new password.", 400)
    if password != confirmation:
        return reset_page("Passwords do not match.", 400)

    old_hash = user.password_hash
    new_hash = generate_password_hash(password)
    # Only the first request using this password version can complete a reset.
    result = db.session.execute(
        db.update(User).where(User.id == user.id, User.password_hash == old_hash)
        .values(password_hash=new_hash).execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.session.rollback()
        return restart_recovery()
    db.session.commit()
    clear_recovery_state()
    flash("Your password has been reset. Please log in.", "info")
    return redirect(url_for("main.login"))
