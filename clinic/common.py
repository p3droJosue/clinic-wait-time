"""Notifications for every role: the list page and the live poll behind the pop-up alerts."""
from flask import Blueprint, g, jsonify, render_template, request

from .db import get_db
from .helpers import role_required

bp = Blueprint("common", __name__)
ALL_ROLES = ("patient", "doctor", "frontdesk")


@bp.route("/notifications")
@role_required(*ALL_ROLES)
def notifications():
    db = get_db()
    rows = db.execute("SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 50",
                      (g.user["id"],)).fetchall()
    db.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0", (g.user["id"],))
    return render_template("notifications.html", notes=rows)


@bp.route("/notifications/poll")
@role_required(*ALL_ROLES)
def poll():
    db = get_db()
    after = request.args.get("after", default=0, type=int)
    rows = db.execute("SELECT id, kind, message FROM notifications WHERE user_id = ? AND id > ? ORDER BY id LIMIT 10",
                      (g.user["id"], after)).fetchall()
    unread = db.execute("SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
                        (g.user["id"],)).fetchone()[0]
    return jsonify(items=[dict(r) for r in rows], unread=unread)
