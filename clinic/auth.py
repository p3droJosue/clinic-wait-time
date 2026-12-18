"""Welcome page, sign up (patients) and log in / log out (everyone)."""
import re

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import services
from .db import get_db
from .helpers import clock, home_for, safe_next

bp = Blueprint("auth", __name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@bp.route("/")
def index():
    if g.user:
        return redirect(home_for(g.user))
    demo = None
    if current_app.config.get("SHOW_DEMO_LOGINS"):
        from .seed import DEMO_PASSWORD, DESK_EMAIL, DOCTOR_EMAIL, PATIENT_EMAIL
        demo = {"password": DEMO_PASSWORD, "accounts": [
            ("Patient", "María López", PATIENT_EMAIL),
            ("Front desk", "Front Desk", DESK_EMAIL),
            ("Doctor", "Dr. Daniel Ruiz", DOCTOR_EMAIL),
        ]}
    return render_template("index.html", demo=demo)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = services.get_user_by_email(get_db(), request.form.get("email", ""))
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session["user_id"] = user["id"]
            return redirect(safe_next(request.args.get("next")) or home_for(user))
        flash("That email and password don't match. Please try again.", "error")
    return render_template("auth/login.html", email=request.form.get("email", request.args.get("email", "")))


@bp.route("/register", methods=["GET", "POST"])
def register():
    form = request.form
    if request.method == "POST":
        name, email = form.get("name", "").strip(), form.get("email", "").strip().lower()
        password = form.get("password", "")
        errors = []
        if len(name) < 2:
            errors.append("Please enter your full name.")
        if not EMAIL_RE.match(email):
            errors.append("Please enter a valid email address.")
        if len(password) < 8:
            errors.append("Your password needs at least 8 characters.")
        if not errors:
            try:
                user_id = services.create_user(get_db(), name, email, generate_password_hash(password), "patient",
                                               clock(), phone=form.get("phone"))
            except services.RuleError as exc:
                errors.append(str(exc))
            else:
                session.clear()
                session["user_id"] = user_id
                flash(f"Welcome, {name.split()[0]}! Find a doctor and pick a time.", "success")
                return redirect(url_for("patient.doctors"))
        for error in errors:
            flash(error, "error")
    return render_template("auth/register.html", form=form)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You're logged out.", "success")
    return redirect(url_for("auth.index"))
