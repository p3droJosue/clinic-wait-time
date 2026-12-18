"""Doctor side: today's panel (waiting room, schedule, alerts), the guided consult,
the prescription that closes it, and rating the patient."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import services as s
from .consult_script import plan_for
from .db import get_db
from .helpers import clock, role_required

bp = Blueprint("doctor", __name__, url_prefix="/doctor")


def _me(db):
    return s.get_doctor_for_user(db, g.user["id"]) or abort(403)


def _panel_context(db, doctor, now):
    alerts = db.execute("SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 8",
                        (g.user["id"],)).fetchall()
    return {"doctor": doctor, "day": s.doctor_day(db, doctor, now), "alerts": alerts}


@bp.route("/")
@role_required("doctor")
def panel():
    db, now = get_db(), clock()
    return render_template("doctor/panel.html", **_panel_context(db, _me(db), now))


@bp.route("/panel/live")
@role_required("doctor")
def panel_live():
    db, now = get_db(), clock()
    return render_template("doctor/_panel_body.html", **_panel_context(db, _me(db), now))


@bp.route("/call-next", methods=["POST"])
@role_required("doctor")
def call_next():
    db, now = get_db(), clock()
    doctor = _me(db)
    nxt = s.next_checked_in(db, doctor["id"], now)
    if nxt is None:
        flash("Nobody is in the waiting room yet.", "error")
        return redirect(url_for(".panel"))
    return _start(db, doctor, nxt["id"], now)


@bp.route("/appointments/<int:appt_id>/start", methods=["POST"])
@role_required("doctor")
def start(appt_id):
    db, now = get_db(), clock()
    return _start(db, _me(db), appt_id, now)


def _start(db, doctor, appt_id, now):
    try:
        s.start_consult(db, appt_id, doctor["id"], now)
    except s.RuleError as exc:
        flash(str(exc), "error")
        return redirect(url_for(".panel"))
    return redirect(url_for(".consult", appt_id=appt_id))


@bp.route("/appointments/<int:appt_id>")
@role_required("doctor")
def consult(appt_id):
    db, now = get_db(), clock()
    doctor = _me(db)
    appt = s.appointment_for_doctor(db, appt_id, doctor["id"])
    minutes = int((appt["end_at"] - appt["start_at"]).total_seconds() // 60)
    elapsed = int((now - appt["started_at"]).total_seconds()) if appt["started_at"] else 0
    return render_template(
        "doctor/consult.html", doctor=doctor, appt=appt, minutes=minutes, elapsed=max(0, elapsed),
        phases=plan_for(minutes), history=s.patient_visit_history(db, appt["patient_id"], appt_id),
        rating=s.patient_rating(db, appt["patient_id"]), prescription=s.get_prescription(db, appt_id),
        survey=s.get_survey(db, appt_id, "doctor"),
    )


@bp.route("/appointments/<int:appt_id>/finish", methods=["POST"])
@role_required("doctor")
def finish(appt_id):
    db, now = get_db(), clock()
    doctor = _me(db)
    form = request.form
    try:
        s.finish_consult(db, appt_id, doctor["id"], now, form.get("diagnosis"), form.get("medications", ""),
                         form.get("instructions", ""), form.get("studies", ""), form.get("follow_up", ""))
    except s.RuleError as exc:
        flash(str(exc), "error")
        return redirect(url_for(".consult", appt_id=appt_id))
    flash("Consultation finished. The prescription is now in the patient's app.", "success")
    return redirect(url_for(".survey", appt_id=appt_id))


@bp.route("/appointments/<int:appt_id>/survey", methods=["GET", "POST"])
@role_required("doctor")
def survey(appt_id):
    db, now = get_db(), clock()
    appt = s.appointment_for_doctor(db, appt_id, _me(db)["id"])
    if request.method == "POST":
        try:
            s.submit_survey(db, appt, "doctor", request.form.get("rating"), request.form.get("comment"), now)
        except s.RuleError as exc:
            flash(str(exc), "error")
        else:
            flash("Thanks! Rating saved.", "success")
            return redirect(url_for(".panel"))
    return render_template("survey.html", appt=appt, about=appt["patient_name"],
                           question=f"How was the visit with {appt['patient_name']}?",
                           hint="Punctuality, preparation (studies, medicines list) and communication.",
                           action=url_for(".survey", appt_id=appt_id), back=url_for(".panel"))
