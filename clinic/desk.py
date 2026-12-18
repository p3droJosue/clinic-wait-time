"""Front desk: today's arrivals across all doctors and the check-in button."""
from flask import Blueprint, flash, redirect, render_template, request, url_for

from . import services as s
from .db import get_db
from .helpers import clock, role_required

bp = Blueprint("desk", __name__, url_prefix="/desk")


def _context(query):
    items, doctors = s.desk_day(get_db(), clock(), query or None)
    return {"items": items, "doctors": doctors, "query": query}


@bp.route("/")
@role_required("frontdesk")
def today():
    query = request.args.get("q", "").strip()
    return render_template("desk/today.html", **_context(query))


@bp.route("/live")
@role_required("frontdesk")
def live():
    return render_template("desk/_desk_body.html", **_context(request.args.get("q", "").strip()))


@bp.route("/appointments/<int:appt_id>/checkin", methods=["POST"])
@role_required("frontdesk")
def checkin(appt_id):
    try:
        appt = s.check_in(get_db(), appt_id, clock())
    except s.RuleError as exc:
        flash(str(exc), "error")
    else:
        flash(f"{appt['patient_name']} is checked in. {appt['doctor_name']} has been notified.", "success")
    return redirect(url_for(".today", q=request.form.get("q") or None))
