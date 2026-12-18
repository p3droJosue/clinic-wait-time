"""Web helpers shared by the blueprints: the clock, CSRF, login and role checks."""
import functools
import secrets
from datetime import date, datetime

from flask import abort, current_app, g, redirect, request, session, url_for


def clock():
    """The current time. Tests swap in a fixed clock through the NOW_FUNC setting."""
    now_func = current_app.config.get("NOW_FUNC") or datetime.now
    return now_func().replace(microsecond=0)


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def check_csrf():
    sent = (request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or "").encode()
    expected = session.get("csrf_token", "").encode()
    if not sent or not expected or not secrets.compare_digest(sent, expected):
        abort(400, "Your form expired. Please go back, reload the page and try again.")


def role_required(*roles):
    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.login", next=request.path))
            if g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def home_for(user):
    return url_for({"patient": "patient.dashboard", "doctor": "doctor.panel",
                    "frontdesk": "desk.today"}[user["role"]])


def safe_next(target):
    """Only follow local redirects after login."""
    return target if target and target.startswith("/") and not target.startswith("//") else None


def parse_datetime(value):
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        abort(400, "That date and time doesn't look right.")


def parse_date(value, default):
    if not value:
        return default
    try:
        return date.fromisoformat(value)
    except ValueError:
        return default
