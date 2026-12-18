"""Clinic Wait Time: appointments, live wait times and guided consults for a small clinic."""
import os
import secrets
from pathlib import Path

import click
from flask import Flask, g, render_template, request, session

from . import db as dbmod
from . import services
from .helpers import check_csrf, clock, csrf_token


def _secret_key(instance_path):
    """Use CLINIC_SECRET_KEY if set; otherwise keep a random key in the instance folder."""
    if os.environ.get("CLINIC_SECRET_KEY"):
        return os.environ["CLINIC_SECRET_KEY"]
    key_file = Path(instance_path) / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
        key_file.chmod(0o600)
    return key_file.read_text().strip()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.config.update(
        DATABASE=str(Path(app.instance_path) / "clinic.sqlite3"),
        NOW_FUNC=None,          # tests replace the clock
        AUTO_SEED=True,         # load demo data into an empty database
        SHOW_DEMO_LOGINS=True,  # list the demo accounts on the welcome page
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _secret_key(app.instance_path)

    app.teardown_appcontext(dbmod.close_db)
    with app.app_context():
        conn = dbmod.get_db()
        dbmod.init_schema(conn)
        if app.config["AUTO_SEED"] and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            from .seed import seed_demo
            seed_demo(conn, clock())

    from . import auth, common, desk, doctor, patient
    for module in (auth, common, patient, doctor, desk):
        app.register_blueprint(module.bp)

    @app.before_request
    def before_request():
        if request.endpoint == "static":
            return
        if request.method == "POST":
            check_csrf()
        conn = dbmod.get_db()
        services.run_housekeeping(conn, clock())
        user_id = session.get("user_id")
        g.user = services.get_user(conn, user_id) if user_id else None

    @app.context_processor
    def template_globals():
        unread, last_note = 0, 0
        if g.get("user"):
            row = dbmod.get_db().execute(
                "SELECT COALESCE(SUM(is_read = 0), 0), COALESCE(MAX(id), 0) FROM notifications WHERE user_id = ?",
                (g.user["id"],)).fetchone()
            unread, last_note = row[0], row[1]
        return {"csrf_token": csrf_token, "unread_count": unread, "last_note_id": last_note,
                "STATUS_LABELS": services.STATUS_LABELS, "now": clock()}

    app.add_template_filter(lambda dt: dt.strftime("%H:%M") if dt else "", "hm")
    app.add_template_filter(lambda dt: services.day_text(dt) if dt else "", "day")
    app.add_template_filter(services.money, "money")
    app.add_template_filter(lambda name: name.split()[0] if name else "", "first_name")

    @app.errorhandler(services.NotAllowed)
    def not_allowed(_exc):
        return render_template("error.html", code=404, message="We couldn't find that page."), 404

    for code, message in [(400, "Something in that request didn't look right."),
                          (403, "That page isn't available for your account."),
                          (404, "We couldn't find that page.")]:
        def handler(exc, code=code, message=message):
            detail = getattr(exc, "description", None)
            text = detail if code == 400 and detail and "browser" not in detail else message
            return render_template("error.html", code=code, message=text), code
        app.register_error_handler(code, handler)

    @app.cli.command("reset-demo")
    def reset_demo_command():
        """Wipe the database and load fresh demo data around the current time."""
        from .seed import reset_demo
        reset_demo(dbmod.get_db(), clock())
        click.echo("Demo data reset.")

    @app.cli.command("housekeeping")
    def housekeeping_command():
        """Mark no-shows and send reminders (safe to run from cron every few minutes)."""
        result = services.run_housekeeping(dbmod.get_db(), clock())
        click.echo(f"No-shows marked: {result['no_shows']}, reminders sent: {result['reminders']}")

    return app
