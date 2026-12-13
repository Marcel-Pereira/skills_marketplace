"""Profile choices, validation and public card details."""
from datetime import date, datetime
from importlib import resources
from zoneinfo import ZoneInfo, available_timezones

import pycountry

from app.models import normalize_string


COUNTRY_OPTIONS = sorted(
    ((country.alpha_2, getattr(country, "common_name", country.name))
     for country in pycountry.countries),
    key=lambda option: option[1].casefold(),
)
COUNTRY_CODES = {code for code, name in COUNTRY_OPTIONS}
# "localtime" means the server's timezone, so don't offer it as a user option.
# Every name Python knows is accepted, including old aliases like America/Buenos_Aires.
TIMEZONE_NAMES = set(available_timezones() - {"localtime"})
# The menu only offers the official list (zone.tab, shipped with tzdata), so each place
# appears once, e.g. America/Argentina/Buenos_Aires without its old alias.
TIMEZONE_OPTIONS = sorted(
    {line.split("\t")[2] for line in
     resources.files("tzdata.zoneinfo").joinpath("zone.tab").read_text().splitlines()
     if line and not line.startswith("#")} | {"UTC"}
)
COUNTRY_NAMES = dict(COUNTRY_OPTIONS)


def about_person(user, now=None):
    """Show valid country and clock details on public cards; birth dates stay private."""
    parts = []
    if user.country_code in COUNTRY_NAMES:
        parts.append(COUNTRY_NAMES[user.country_code])
    if user.timezone in TIMEZONE_NAMES:
        now = now or datetime.now(ZoneInfo("UTC"))
        local_time = now.astimezone(ZoneInfo(user.timezone))
        parts.append(local_time.strftime("%I:%M %p").lstrip("0") + " local time")
    return " · ".join(parts)


def profile_values(user):
    return {
        "bio": user.bio or "",
        "date_of_birth": user.date_of_birth.isoformat() if user.date_of_birth else "",
        "country_code": user.country_code or "",
        "timezone": user.timezone or "",
    }


def validate_profile_details(form, user):
    """Return displayed values, proposed changes and errors without changing the user."""
    values = profile_values(user)
    changes = {}
    errors = {}
    for field in values:
        if field in form:
            values[field] = form[field].strip()
            changes[field] = values[field] or None

    if "country_code" in changes:
        values["country_code"] = values["country_code"].upper()
        changes["country_code"] = values["country_code"] or None
        if (changes["country_code"] and changes["country_code"] not in COUNTRY_CODES
                and changes["country_code"] != user.country_code):
            errors["country_code"] = "Choose a valid country."

    if (changes.get("timezone") and changes["timezone"] not in TIMEZONE_NAMES
            and changes["timezone"] != user.timezone):
        errors["timezone"] = "Choose a valid timezone."

    if "date_of_birth" in changes and changes["date_of_birth"]:
        try:
            birthday = date.fromisoformat(values["date_of_birth"])
            if birthday.isoformat() != values["date_of_birth"]:
                raise ValueError
        except ValueError:
            changes["date_of_birth"] = None
            errors["date_of_birth"] = "Enter a valid date of birth."
        else:
            changes["date_of_birth"] = birthday
            if birthday > date.today():
                errors["date_of_birth"] = "Date of birth cannot be in the future."

    return values, changes, errors


def profile_account_values(user):
    """Only the question selection is safe to populate in the account form."""
    return {"security_question_id": str(user.security_question_id or "")}


def validate_profile_account(form, user, security_questions):
    """Propose optional credential changes without mutating the user or displaying secrets."""
    values = profile_account_values(user)
    changes = {}
    errors = {}

    password = form.get("password", "")
    confirmation = form.get("confirm_password", "")
    if password or confirmation:
        if password != confirmation:
            errors["password"] = "Ensure you fill in both password and confirm password."
        else:
            changes["password"] = password

    submitted_question_id = form.get("security_question_id", "").strip()
    if "security_question_id" in form:
        values["security_question_id"] = submitted_question_id
    answer = form.get("security_answer", "")
    normalized_answer = normalize_string(answer)
    if len(answer) > 255 or len(normalized_answer) > 255:
        errors["security_answer"] = "Security answers must be 255 characters or fewer."

    question = None
    if submitted_question_id:
        try:
            question_id = int(submitted_question_id)
        except ValueError:
            question_id = None
        question = next((question for question in security_questions
                         if question.id == question_id), None)
        if question is None:
            errors["security_question_id"] = "Choose a valid security question."
        else:
            values["security_question_id"] = str(question.id)
            if question.id != user.security_question_id and not normalized_answer:
                errors["security_answer"] = "Enter an answer for your new security question."
    elif normalized_answer:
        errors["security_question_id"] = "Choose a security question for your answer."

    if question is not None and normalized_answer and "security_answer" not in errors:
        changes["security_question"] = question
        changes["security_answer"] = answer

    return values, changes, errors


def local_time(value, fmt, user):
    """Show a stored UTC time (saved without a timezone) in this person's own timezone,
    with the zone's short name, e.g. "09 Dec 07:17 EST". Without a saved timezone it stays in UTC."""
    zone = getattr(user, "timezone", None)
    if zone in TIMEZONE_NAMES:
        when = value.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo(zone))
        return when.strftime(fmt) + " " + zone_label(when)
    return value.strftime(fmt) + " UTC"


def zone_label(when):
    """The zone's short name, e.g. "EST". Some zones only have an offset like "-03" or
    "+0530"; those read as "GMT-3" and "GMT+5:30" instead."""
    name = when.strftime("%Z")
    if name[:1] not in "+-":
        return name
    hours, minutes = int(name[1:3]), name[3:5]
    return f"GMT{name[0]}{hours}" + (f":{minutes}" if minutes and minutes != "00" else "")
