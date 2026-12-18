"""Patient side: find a doctor, book and pay, see the live wait, reschedule or cancel,
read prescriptions, rate visits and browse history."""
from datetime import timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import services as s
from .db import get_db
from .helpers import clock, parse_date, parse_datetime, role_required

bp = Blueprint("patient", __name__, url_prefix="/patient")


def _days(doctor, now):
    days = []
    for offset in range(s.BOOKING_HORIZON_DAYS + 1):
        day = now.date() + timedelta(days=offset)
        days.append({"date": day, "works": s.works_on(doctor, day)})
    return days


def _first_open_day(db, doctor, now):
    first = s.next_available_slot(db, doctor, now)
    return first.date() if first else now.date()


@bp.route("/")
@role_required("patient")
def dashboard():
    db, now = get_db(), clock()
    appts = s.patient_appointments(db, g.user["id"])
    upcoming = [a for a in appts if a["status"] in s.ACTIVE]
    past = sorted((a for a in appts if a["status"] not in s.ACTIVE), key=lambda a: a["start_at"], reverse=True)
    rated = {r[0] for r in db.execute(
        "SELECT appointment_id FROM surveys s JOIN appointments a ON a.id = s.appointment_id"
        " WHERE a.patient_id = ? AND s.rater_role = 'patient'", (g.user["id"],))}
    return render_template(
        "patient/dashboard.html",
        upcoming=upcoming,
        waits={a["id"]: s.wait_info(db, a, now) for a in upcoming},
        past=past,
        to_rate=[a for a in past if a["status"] == "completed" and a["id"] not in rated],
        prescriptions=s.patient_prescriptions(db, g.user["id"]),
        payments=s.patient_payments(db, g.user["id"]),
    )


@bp.route("/doctors")
@role_required("patient")
def doctors():
    db, now = get_db(), clock()
    specialty = request.args.get("specialty") or None
    query = request.args.get("q", "").strip() or None
    found = s.list_doctors(db, specialty, query)
    return render_template("patient/doctors.html", doctors=found, specialties=s.list_specialties(db),
                           specialty=specialty, query=query or "",
                           next_slots={d["id"]: s.next_available_slot(db, d, now) for d in found})


@bp.route("/doctors/<int:doctor_id>")
@role_required("patient")
def doctor_slots(doctor_id):
    db, now = get_db(), clock()
    doctor = s.get_doctor(db, doctor_id) or abort(404)
    day = parse_date(request.args.get("date"), None) or _first_open_day(db, doctor, now)
    return render_template("patient/slots.html", doctor=doctor, day=day, days=_days(doctor, now),
                           slots=s.available_slots(db, doctor, day, now), appt=None, terms=None)


@bp.route("/book", methods=["GET", "POST"])
@role_required("patient")
def book():
    db, now = get_db(), clock()
    source = request.form if request.method == "POST" else request.args
    doctor = s.get_doctor(db, source.get("doctor_id", type=int)) or abort(404)
    start = parse_datetime(source.get("start"))
    if request.method == "POST":
        try:
            appt_id = s.book_appointment(db, g.user["id"], doctor["id"], start, request.form.get("reason"), now)
        except s.RuleError as exc:
            flash(str(exc), "error")
            return redirect(url_for(".doctor_slots", doctor_id=doctor["id"], date=start.date().isoformat()))
        flash(f"You're booked with {doctor['name']} {s.when_text(start, now)}. Payment received.", "success")
        return redirect(url_for(".appointment", appt_id=appt_id))
    if start not in s.available_slots(db, doctor, start.date(), now):
        flash("That time is no longer available. Please pick another.", "error")
        return redirect(url_for(".doctor_slots", doctor_id=doctor["id"], date=start.date().isoformat()))
    return render_template("patient/confirm.html", doctor=doctor, start=start, appt=None, terms=None,
                           checkin_opens=start - s.CHECKIN_OPENS_BEFORE,
                           free_until=start - s.FREE_CHANGE_NOTICE, late_fee=doctor["fee"] * s.LATE_CHANGE_FEE_RATE)


@bp.route("/appointments/<int:appt_id>")
@role_required("patient")
def appointment(appt_id):
    db, now = get_db(), clock()
    appt = s.appointment_for_patient(db, appt_id, g.user["id"])
    payments = db.execute("SELECT * FROM payments WHERE appointment_id = ? ORDER BY id", (appt_id,)).fetchall()
    return render_template("patient/appointment.html", appt=appt, wait=s.wait_info(db, appt, now),
                           can_change=s.can_change(appt, now), terms=s.change_terms(appt, now),
                           prescription=s.get_prescription(db, appt_id), survey=s.get_survey(db, appt_id, "patient"),
                           payments=payments)


@bp.route("/appointments/<int:appt_id>/wait")
@role_required("patient")
def wait_card(appt_id):
    db, now = get_db(), clock()
    appt = s.appointment_for_patient(db, appt_id, g.user["id"])
    return render_template("patient/_wait_card.html", appt=appt, wait=s.wait_info(db, appt, now))


@bp.route("/appointments/<int:appt_id>/cancel", methods=["POST"])
@role_required("patient")
def cancel(appt_id):
    try:
        terms = s.cancel_appointment(get_db(), appt_id, g.user["id"], clock())
    except s.RuleError as exc:
        flash(str(exc), "error")
    else:
        message = f"Appointment cancelled. Refund: {s.money(terms['refund'])}."
        if terms["fee"]:
            message += f" Late-cancellation fee kept: {s.money(terms['fee'])}."
        flash(message, "success")
    return redirect(url_for(".appointment", appt_id=appt_id))


@bp.route("/appointments/<int:appt_id>/reschedule")
@role_required("patient")
def reschedule(appt_id):
    db, now = get_db(), clock()
    appt = s.appointment_for_patient(db, appt_id, g.user["id"])
    if not s.can_change(appt, now):
        flash("This appointment can no longer be rescheduled.", "error")
        return redirect(url_for(".appointment", appt_id=appt_id))
    doctor = s.get_doctor(db, appt["doctor_id"])
    day = parse_date(request.args.get("date"), None) or _first_open_day(db, doctor, now)
    return render_template("patient/slots.html", doctor=doctor, day=day, days=_days(doctor, now),
                           slots=s.available_slots(db, doctor, day, now), appt=appt, terms=s.change_terms(appt, now))


@bp.route("/appointments/<int:appt_id>/reschedule/confirm", methods=["GET", "POST"])
@role_required("patient")
def reschedule_confirm(appt_id):
    db, now = get_db(), clock()
    appt = s.appointment_for_patient(db, appt_id, g.user["id"])
    source = request.form if request.method == "POST" else request.args
    start = parse_datetime(source.get("start"))
    if request.method == "POST":
        try:
            terms = s.reschedule_appointment(db, appt_id, g.user["id"], start, now)
        except s.RuleError as exc:
            flash(str(exc), "error")
            return redirect(url_for(".reschedule", appt_id=appt_id, date=start.date().isoformat()))
        message = f"Rescheduled to {s.when_text(start, now)}."
        if terms["fee"]:
            message += f" Late-change fee charged: {s.money(terms['fee'])}."
        flash(message, "success")
        return redirect(url_for(".appointment", appt_id=appt_id))
    doctor = s.get_doctor(db, appt["doctor_id"])
    return render_template("patient/confirm.html", doctor=doctor, start=start, appt=appt,
                           terms=s.change_terms(appt, now), checkin_opens=start - s.CHECKIN_OPENS_BEFORE,
                           free_until=start - s.FREE_CHANGE_NOTICE, late_fee=appt["paid_amount"] * s.LATE_CHANGE_FEE_RATE)


@bp.route("/appointments/<int:appt_id>/survey", methods=["GET", "POST"])
@role_required("patient")
def survey(appt_id):
    db, now = get_db(), clock()
    appt = s.appointment_for_patient(db, appt_id, g.user["id"])
    if request.method == "POST":
        try:
            s.submit_survey(db, appt, "patient", request.form.get("rating"), request.form.get("comment"), now)
        except s.RuleError as exc:
            flash(str(exc), "error")
        else:
            flash("Thanks for rating your visit!", "success")
            return redirect(url_for(".appointment", appt_id=appt_id))
    return render_template("survey.html", appt=appt, about=appt["doctor_name"],
                           question=f"How was your visit with {appt['doctor_name']}?",
                           hint="Were you seen on time? Did you feel heard? Were all your doubts answered?",
                           action=url_for(".survey", appt_id=appt_id),
                           back=url_for(".appointment", appt_id=appt_id))
