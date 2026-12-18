"""Clinic rules: booking and payment, changes and fees, check-in, the live queue, consults.

Every function takes the database connection and the current time explicitly, so each rule
can be tested at any moment of the day without waiting for the real clock.
"""
from __future__ import annotations

import math
import secrets
import sqlite3
from datetime import datetime, time, timedelta

from .db import transaction

# --- Policy (from the technical spec) -----------------------------------------------------
CHECKIN_OPENS_BEFORE = timedelta(minutes=30)  # check-in opens 30 min before the appointment
CHECKIN_TOLERANCE = timedelta(minutes=5)      # ...and closes 5 min after; then it's a no-show
ARRIVE_BEFORE = timedelta(minutes=5)          # what we ask patients to aim for
FREE_CHANGE_NOTICE = timedelta(hours=24)      # reschedule or cancel free with 24 h notice
LATE_CHANGE_FEE_RATE = 0.5                    # otherwise 50 % of the consultation fee
REMINDER_LEAD = timedelta(hours=26)           # reminder lands before the free-change deadline
BOOKING_HORIZON_DAYS = 14
OVERRUN_GRACE = timedelta(minutes=2)          # assumed extra time when a consult runs over
ON_TIME_MARGIN_MIN = 2                        # up to 2 min behind still counts as "on time"
CURRENCY = "$"

ACTIVE = ("scheduled", "checked_in", "in_progress")
BLOCKING = ACTIVE + ("completed",)

STATUS_LABELS = {
    "scheduled": "Booked",
    "checked_in": "Checked in",
    "in_progress": "With the doctor",
    "completed": "Completed",
    "cancelled": "Cancelled",
    "no_show": "Missed",
}


class RuleError(Exception):
    """A clinic rule blocked the action. The message is written for the person using the app."""


class NotAllowed(Exception):
    """The record doesn't exist or doesn't belong to the person asking (shown as 404)."""


# --- Small helpers --------------------------------------------------------------------------
def _marks(values):
    return ",".join("?" * len(values))


def money(amount):
    sign = "-" if amount < 0 else ""
    return f"{sign}{CURRENCY}{abs(amount):,.2f}"


def minutes_between(start, end):
    """Whole minutes from start to end, rounded up, never negative."""
    return max(0, math.ceil((end - start).total_seconds() / 60))


def day_bounds(day):
    start = datetime.combine(day, time.min)
    return start, start + timedelta(days=1)


def day_text(dt):
    return f"{dt:%a} {dt.day} {dt:%b}"


def when_text(dt, now):
    """'today at 10:30', 'tomorrow at 10:30' or 'Mon 4 Jan at 10:30'."""
    if dt.date() == now.date():
        label = "today"
    elif dt.date() == now.date() + timedelta(days=1):
        label = "tomorrow"
    else:
        label = day_text(dt)
    return f"{label} at {dt:%H:%M}"


def notify(db, user_id, message, kind, appointment_id, now):
    db.execute(
        "INSERT INTO notifications (user_id, appointment_id, kind, message, created_at) VALUES (?,?,?,?,?)",
        (user_id, appointment_id, kind, message, now),
    )


def _record_payment(db, appt_id, patient_id, kind, amount, note, now):
    """Demo payment ledger: records the movement with a reference; no real money moves."""
    reference = "DEMO-" + secrets.token_hex(4).upper()
    db.execute(
        "INSERT INTO payments (appointment_id, patient_id, kind, amount, reference, note, created_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (appt_id, patient_id, kind, round(amount, 2), reference, note, now),
    )
    return reference


# --- Users ----------------------------------------------------------------------------------
def get_user(db, user_id):
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_email(db, email):
    return db.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()


def create_user(db, name, email, password_hash, role, now, phone=None):
    try:
        with transaction(db):
            cur = db.execute(
                "INSERT INTO users (name, email, phone, password_hash, role, created_at) VALUES (?,?,?,?,?,?)",
                (name.strip(), email.strip().lower(), (phone or "").strip() or None, password_hash, role, now),
            )
    except sqlite3.IntegrityError:
        raise RuleError("An account with that email already exists. Try logging in.") from None
    return cur.lastrowid


# --- Doctors --------------------------------------------------------------------------------
DOCTOR_SQL = """
SELECT d.*, u.name, u.email,
  (SELECT ROUND(AVG(s.rating), 1) FROM surveys s JOIN appointments a ON a.id = s.appointment_id
    WHERE a.doctor_id = d.id AND s.rater_role = 'patient') AS avg_rating,
  (SELECT COUNT(*) FROM surveys s JOIN appointments a ON a.id = s.appointment_id
    WHERE a.doctor_id = d.id AND s.rater_role = 'patient') AS rating_count
FROM doctors d JOIN users u ON u.id = d.user_id
"""


def get_doctor(db, doctor_id):
    return db.execute(DOCTOR_SQL + " WHERE d.id = ?", (doctor_id,)).fetchone()


def get_doctor_for_user(db, user_id):
    return db.execute(DOCTOR_SQL + " WHERE d.user_id = ?", (user_id,)).fetchone()


def list_doctors(db, specialty=None, query=None):
    sql, args = DOCTOR_SQL + " WHERE 1 = 1", []
    if specialty:
        sql += " AND d.specialty = ?"
        args.append(specialty)
    if query:
        sql += " AND (u.name LIKE ? OR d.specialty LIKE ?)"
        args += [f"%{query}%", f"%{query}%"]
    return db.execute(sql + " ORDER BY d.specialty, u.name", args).fetchall()


def list_specialties(db):
    return [r[0] for r in db.execute("SELECT DISTINCT specialty FROM doctors ORDER BY specialty")]


def _hhmm(text):
    hours, minutes = map(int, text.split(":"))
    return time(hours, minutes)


def works_on(doctor, day):
    return str(day.weekday()) in doctor["work_days"].split(",")


def generate_slots(doctor, day):
    """All slot start times in the doctor's working hours for that day."""
    if not works_on(doctor, day):
        return []
    step = timedelta(minutes=doctor["slot_minutes"])
    cursor = datetime.combine(day, _hhmm(doctor["work_start"]))
    end = datetime.combine(day, _hhmm(doctor["work_end"]))
    slots = []
    while cursor + step <= end:
        slots.append(cursor)
        cursor += step
    return slots


def available_slots(db, doctor, day, now):
    """Free, future slots for one day within the booking horizon."""
    if day < now.date() or day > now.date() + timedelta(days=BOOKING_HORIZON_DAYS):
        return []
    start, end = day_bounds(day)
    busy = db.execute(
        f"SELECT start_at, end_at FROM appointments WHERE doctor_id = ? AND start_at < ? AND end_at > ?"
        f" AND status IN ({_marks(BLOCKING)})",
        (doctor["id"], end, start, *BLOCKING),
    ).fetchall()
    step = timedelta(minutes=doctor["slot_minutes"])
    return [
        slot for slot in generate_slots(doctor, day)
        if slot > now and not any(slot < b["end_at"] and slot + step > b["start_at"] for b in busy)
    ]


def next_available_slot(db, doctor, now):
    for offset in range(BOOKING_HORIZON_DAYS + 1):
        slots = available_slots(db, doctor, now.date() + timedelta(days=offset), now)
        if slots:
            return slots[0]
    return None


# --- Appointments ---------------------------------------------------------------------------
APPT_SQL = """
SELECT a.*, p.name AS patient_name, p.phone AS patient_phone,
       du.name AS doctor_name, du.id AS doctor_user_id,
       d.specialty, d.room, d.fee, d.slot_minutes
FROM appointments a
JOIN users p ON p.id = a.patient_id
JOIN doctors d ON d.id = a.doctor_id
JOIN users du ON du.id = d.user_id
"""


def get_appointment(db, appt_id):
    return db.execute(APPT_SQL + " WHERE a.id = ?", (appt_id,)).fetchone()


def appointment_for_patient(db, appt_id, patient_id):
    appt = get_appointment(db, appt_id)
    if appt is None or appt["patient_id"] != patient_id:
        raise NotAllowed()
    return appt


def appointment_for_doctor(db, appt_id, doctor_id):
    appt = get_appointment(db, appt_id)
    if appt is None or appt["doctor_id"] != doctor_id:
        raise NotAllowed()
    return appt


def patient_appointments(db, patient_id):
    return db.execute(APPT_SQL + " WHERE a.patient_id = ? ORDER BY a.start_at", (patient_id,)).fetchall()


def _check_patient_free(db, patient_id, start, end, exclude_id=0):
    clash = db.execute(
        f"SELECT 1 FROM appointments WHERE patient_id = ? AND status IN ({_marks(ACTIVE)})"
        " AND start_at < ? AND end_at > ? AND id != ?",
        (patient_id, *ACTIVE, end, start, exclude_id),
    ).fetchone()
    if clash:
        raise RuleError("You already have another appointment at that time.")


def book_appointment(db, patient_id, doctor_id, start, reason, now):
    """Book a free slot and take the consultation fee (demo payment). Returns the appointment id."""
    doctor = get_doctor(db, doctor_id)
    if doctor is None:
        raise RuleError("That doctor could not be found.")
    end = start + timedelta(minutes=doctor["slot_minutes"])
    with transaction(db):
        if start not in available_slots(db, doctor, start.date(), now):
            raise RuleError("Sorry, that time was just taken or is no longer available. Please pick another.")
        _check_patient_free(db, patient_id, start, end)
        appt_id = db.execute(
            "INSERT INTO appointments (patient_id, doctor_id, start_at, end_at, reason, paid_amount, created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (patient_id, doctor_id, start, end, (reason or "").strip()[:500], doctor["fee"], now),
        ).lastrowid
        _record_payment(db, appt_id, patient_id, "consult", doctor["fee"],
                        f"Consultation with {doctor['name']}", now)
        patient = get_user(db, patient_id)
        notify(db, doctor["user_id"], f"New booking: {patient['name']}, {when_text(start, now)}.",
               "booking", appt_id, now)
        notify(db, patient_id,
               f"Booked and paid: {doctor['name']}, {when_text(start, now)}. "
               f"Check in at the front desk from {start - CHECKIN_OPENS_BEFORE:%H:%M}.",
               "booking", appt_id, now)
    return appt_id


def can_change(appt, now):
    return appt["status"] == "scheduled" and appt["start_at"] > now


def change_terms(appt, now):
    """Is a reschedule or cancellation free right now, and if not, what does it cost?"""
    deadline = appt["start_at"] - FREE_CHANGE_NOTICE
    free = now <= deadline
    fee = 0.0 if free else round(appt["paid_amount"] * LATE_CHANGE_FEE_RATE, 2)
    return {"free": free, "deadline": deadline, "fee": fee,
            "refund": round(appt["paid_amount"] - fee, 2)}


def _require_changeable(appt, now):
    if appt["status"] != "scheduled":
        raise RuleError(f"This appointment can't be changed: it is {STATUS_LABELS[appt['status']].lower()}.")
    if appt["start_at"] <= now:
        raise RuleError("This appointment has already started.")


def cancel_appointment(db, appt_id, patient_id, now):
    with transaction(db):
        appt = appointment_for_patient(db, appt_id, patient_id)
        _require_changeable(appt, now)
        terms = change_terms(appt, now)
        db.execute("UPDATE appointments SET status = 'cancelled', cancelled_at = ? WHERE id = ?", (now, appt_id))
        if terms["refund"] > 0:
            note = "Full refund (cancelled 24 h or more ahead)" if terms["free"] else \
                f"Refund minus {money(terms['fee'])} late-cancellation fee"
            _record_payment(db, appt_id, patient_id, "refund", -terms["refund"], note, now)
        notify(db, appt["doctor_user_id"],
               f"Cancelled: {appt['patient_name']}, {when_text(appt['start_at'], now)}. The slot is free again.",
               "cancelled", appt_id, now)
        message = f"Cancelled your appointment with {appt['doctor_name']}. Refund: {money(terms['refund'])}."
        if not terms["free"]:
            message += f" A {money(terms['fee'])} late-cancellation fee was kept (less than 24 h notice)."
        notify(db, patient_id, message, "cancelled", appt_id, now)
    return terms


def reschedule_appointment(db, appt_id, patient_id, new_start, now):
    with transaction(db):
        appt = appointment_for_patient(db, appt_id, patient_id)
        _require_changeable(appt, now)
        doctor = get_doctor(db, appt["doctor_id"])
        if new_start not in available_slots(db, doctor, new_start.date(), now):
            raise RuleError("Sorry, that time was just taken or is no longer available. Please pick another.")
        new_end = new_start + timedelta(minutes=doctor["slot_minutes"])
        _check_patient_free(db, patient_id, new_start, new_end, exclude_id=appt_id)
        terms = change_terms(appt, now)
        db.execute(
            "UPDATE appointments SET start_at = ?, end_at = ?, reschedule_count = reschedule_count + 1,"
            " reminder_sent = 0 WHERE id = ?",
            (new_start, new_end, appt_id),
        )
        if terms["fee"] > 0:
            _record_payment(db, appt_id, patient_id, "late_change_fee", terms["fee"],
                            "Late reschedule fee (less than 24 h notice)", now)
        notify(db, appt["doctor_user_id"],
               f"Rescheduled: {appt['patient_name']} moved from {when_text(appt['start_at'], now)} "
               f"to {when_text(new_start, now)}.", "rescheduled", appt_id, now)
        message = f"Rescheduled: {appt['doctor_name']}, now {when_text(new_start, now)}."
        if terms["fee"]:
            message += f" A {money(terms['fee'])} late-change fee was charged."
        notify(db, patient_id, message, "rescheduled", appt_id, now)
    return terms


# --- Check-in -------------------------------------------------------------------------------
def checkin_window(appt):
    return appt["start_at"] - CHECKIN_OPENS_BEFORE, appt["start_at"] + CHECKIN_TOLERANCE


def checkin_state(appt, now):
    """'not_yet', 'open' or 'closed' for a booked appointment; otherwise its status."""
    if appt["status"] != "scheduled":
        return appt["status"]
    opens, closes = checkin_window(appt)
    if now < opens:
        return "not_yet"
    return "open" if now <= closes else "closed"


def check_in(db, appt_id, now):
    """Front desk confirms the patient is physically here."""
    with transaction(db):
        appt = get_appointment(db, appt_id)
        if appt is None:
            raise NotAllowed()
        if appt["status"] != "scheduled":
            raise RuleError(f"{appt['patient_name']} can't be checked in: "
                            f"the appointment is {STATUS_LABELS[appt['status']].lower()}.")
        opens, closes = checkin_window(appt)
        if now < opens:
            on = "" if opens.date() == now.date() else f" on {day_text(opens)}"
            raise RuleError(f"Check-in for {appt['patient_name']} opens at {opens:%H:%M}{on} "
                            "(30 minutes before the appointment).")
        if now > closes:
            raise RuleError(f"The 5-minute tolerance for {appt['patient_name']} ended at {closes:%H:%M}. "
                            "The appointment counts as missed; please book a new time.")
        db.execute("UPDATE appointments SET status = 'checked_in', checked_in_at = ? WHERE id = ?", (now, appt_id))
        day_start, day_end = day_bounds(now.date())
        waiting = db.execute(
            "SELECT COUNT(*) FROM appointments WHERE doctor_id = ? AND status = 'checked_in'"
            " AND start_at >= ? AND start_at < ?",
            (appt["doctor_id"], day_start, day_end),
        ).fetchone()[0]
        notify(db, appt["doctor_user_id"],
               f"{appt['patient_name']} checked in for {appt['start_at']:%H:%M}. "
               f"{waiting} {'patient' if waiting == 1 else 'patients'} in the waiting room.",
               "checkin", appt_id, now)
        notify(db, appt["patient_id"],
               f"You're checked in. We'll let you know as soon as {appt['doctor_name']} is ready.",
               "checkin", appt_id, now)
    return appt


# --- Background rules: no-shows and reminders ----------------------------------------------
def run_housekeeping(db, now):
    """Mark no-shows once the tolerance has passed and send day-before reminders.

    Called on every request (cheap when there is nothing to do) and by `flask housekeeping`.
    """
    cutoff = now - CHECKIN_TOLERANCE
    reminder_until = now + REMINDER_LEAD
    due_sql = ("SELECT EXISTS (SELECT 1 FROM appointments WHERE status = 'scheduled'"
               " AND (start_at < ? OR (reminder_sent = 0 AND start_at > ? AND start_at <= ?)))")
    if not db.execute(due_sql, (cutoff, now, reminder_until)).fetchone()[0]:
        return {"no_shows": 0, "reminders": 0}

    with transaction(db):
        missed = db.execute(APPT_SQL + " WHERE a.status = 'scheduled' AND a.start_at < ?", (cutoff,)).fetchall()
        for appt in missed:
            db.execute("UPDATE appointments SET status = 'no_show' WHERE id = ?", (appt["id"],))
            notify(db, appt["patient_id"],
                   f"You missed your appointment with {appt['doctor_name']} "
                   f"({day_text(appt['start_at'])}, {appt['start_at']:%H:%M}). The consultation fee is kept "
                   "as a missed-appointment fee. You can book a new time whenever you like.",
                   "no_show", appt["id"], now)
            if appt["start_at"].date() == now.date():
                notify(db, appt["doctor_user_id"],
                       f"No-show: {appt['patient_name']} ({appt['start_at']:%H:%M}) didn't check in within "
                       "5 minutes. The next patient can go in.", "no_show", appt["id"], now)

        upcoming = db.execute(
            APPT_SQL + " WHERE a.status = 'scheduled' AND a.reminder_sent = 0 AND a.start_at > ? AND a.start_at <= ?",
            (now, reminder_until),
        ).fetchall()
        for appt in upcoming:
            opens, _ = checkin_window(appt)
            terms = change_terms(appt, now)
            message = (f"Reminder: {appt['doctor_name']}, {when_text(appt['start_at'], now)} ({appt['room']}). "
                       f"Check-in opens at {opens:%H:%M}; please arrive by {appt['start_at'] - ARRIVE_BEFORE:%H:%M}.")
            if terms["free"]:
                message += f" Need a different time? Reschedule free until {when_text(terms['deadline'], now)}."
            else:
                message += f" Changes now carry a {money(terms['fee'])} late-change fee."
            notify(db, appt["patient_id"], message, "reminder", appt["id"], now)
            db.execute("UPDATE appointments SET reminder_sent = 1 WHERE id = ?", (appt["id"],))
    return {"no_shows": len(missed), "reminders": len(upcoming)}


# --- Live queue and wait estimates ----------------------------------------------------------
def queue_projection(db, doctor_id, now):
    """Projected start time of each of the doctor's active appointments today, in calling order.

    The consult in progress runs to its planned end (or a couple more minutes if it is already
    over); everyone else is seen in appointment order, never before their booked time.
    """
    day_start, day_end = day_bounds(now.date())
    rows = db.execute(
        f"SELECT id, start_at, end_at, status, started_at FROM appointments WHERE doctor_id = ?"
        f" AND start_at >= ? AND start_at < ? AND status IN ({_marks(ACTIVE)}) ORDER BY start_at, id",
        (doctor_id, day_start, day_end, *ACTIVE),
    ).fetchall()
    cursor = now
    order = []
    for r in rows:
        if r["status"] == "in_progress":
            planned_end = r["started_at"] + (r["end_at"] - r["start_at"])
            cursor = planned_end if planned_end > now else now + OVERRUN_GRACE
            order.append({"id": r["id"], "est": r["started_at"], "start_at": r["start_at"], "status": r["status"]})
    for r in rows:
        if r["status"] == "in_progress":
            continue
        est = max(cursor, r["start_at"])
        order.append({"id": r["id"], "est": est, "start_at": r["start_at"], "status": r["status"]})
        cursor = est + (r["end_at"] - r["start_at"])
    return order


def _delay_from(order):
    for entry in order:
        if entry["status"] != "in_progress":
            return minutes_between(entry["start_at"], entry["est"])
    return 0


def wait_info(db, appt, now):
    """What the patient sees: when to arrive, and on the day, the live estimate."""
    start = appt["start_at"]
    opens, closes = checkin_window(appt)
    info = {"checkin_opens": opens, "checkin_closes": closes, "arrive_by": start - ARRIVE_BEFORE,
            "checkin_state": checkin_state(appt, now), "live": False}
    if appt["status"] in ("scheduled", "checked_in") and start.date() == now.date():
        order = queue_projection(db, appt["doctor_id"], now)
        for position, entry in enumerate(order):
            if entry["id"] == appt["id"]:
                info.update(live=True, est_start=entry["est"], ahead=position,
                            delay_min=minutes_between(start, entry["est"]),
                            wait_min=minutes_between(now, entry["est"]),
                            doctor_delay_min=_delay_from(order))
                break
    return info


def doctor_day(db, doctor, now):
    """Everything the doctor's panel shows for today."""
    day_start, day_end = day_bounds(now.date())
    rows = db.execute(APPT_SQL + " WHERE a.doctor_id = ? AND a.start_at >= ? AND a.start_at < ?"
                      " ORDER BY a.start_at", (doctor["id"], day_start, day_end)).fetchall()
    order = queue_projection(db, doctor["id"], now)
    current = next((r for r in rows if r["status"] == "in_progress"), None)
    waiting = sorted((r for r in rows if r["status"] == "checked_in"), key=lambda r: (r["start_at"], r["id"]))
    counts = {status: sum(1 for r in rows if r["status"] == status) for status in STATUS_LABELS}
    consult = None
    if current:
        planned = current["end_at"] - current["start_at"]
        elapsed = now - current["started_at"]
        consult = {
            "elapsed_min": int(elapsed.total_seconds() // 60),
            "planned_min": int(planned.total_seconds() // 60),
            "remaining_min": minutes_between(now, current["started_at"] + planned),
            "closing": elapsed >= planned * 0.85,
            "overtime": elapsed > planned,
        }
    return {
        "rows": rows,
        "est": {e["id"]: e["est"] for e in order},
        "current": current,
        "consult": consult,
        "waiting": waiting,
        "next_patient": waiting[0] if waiting else None,
        "counts": counts,
        "delay_min": _delay_from(order),
    }


def next_checked_in(db, doctor_id, now):
    day_start, day_end = day_bounds(now.date())
    return db.execute(
        "SELECT id FROM appointments WHERE doctor_id = ? AND status = 'checked_in'"
        " AND start_at >= ? AND start_at < ? ORDER BY start_at, id LIMIT 1",
        (doctor_id, day_start, day_end),
    ).fetchone()


def desk_day(db, now, query=None):
    """Front desk: today's arrivals across all doctors, plus how each doctor is doing."""
    day_start, day_end = day_bounds(now.date())
    sql, args = APPT_SQL + " WHERE a.start_at >= ? AND a.start_at < ?", [day_start, day_end]
    if query:
        sql += " AND p.name LIKE ?"
        args.append(f"%{query}%")
    rows = db.execute(sql + " ORDER BY a.start_at, du.name", args).fetchall()
    items = [{"appt": r, "checkin": checkin_state(r, now), "opens": checkin_window(r)[0]} for r in rows]
    doctors = []
    for doctor in list_doctors(db):
        day = doctor_day(db, doctor, now)
        if day["rows"]:
            doctors.append({"doctor": doctor, "current": day["current"], "waiting": len(day["waiting"]),
                            "delay_min": day["delay_min"]})
    return items, doctors


# --- The consultation -----------------------------------------------------------------------
def start_consult(db, appt_id, doctor_id, now):
    with transaction(db):
        appt = appointment_for_doctor(db, appt_id, doctor_id)
        if appt["status"] != "checked_in":
            raise RuleError("Only patients who have checked in at the front desk can be called in.")
        busy = db.execute("SELECT 1 FROM appointments WHERE doctor_id = ? AND status = 'in_progress'",
                          (doctor_id,)).fetchone()
        if busy:
            raise RuleError("Finish your current consultation before calling the next patient.")
        db.execute("UPDATE appointments SET status = 'in_progress', started_at = ? WHERE id = ?", (now, appt_id))
        notify(db, appt["patient_id"], f"{appt['doctor_name']} is ready for you. Please go to {appt['room']}.",
               "called", appt_id, now)
    return appt


def finish_consult(db, appt_id, doctor_id, now, diagnosis, medications="", instructions="", studies="",
                   follow_up=""):
    diagnosis = (diagnosis or "").strip()
    if not diagnosis:
        raise RuleError("Please write a diagnosis or summary before finishing the consultation.")
    with transaction(db):
        appt = appointment_for_doctor(db, appt_id, doctor_id)
        if appt["status"] != "in_progress":
            raise RuleError("This consultation isn't in progress.")
        db.execute(
            "INSERT INTO prescriptions (appointment_id, diagnosis, medications, instructions, studies, follow_up,"
            " created_at) VALUES (?,?,?,?,?,?,?)",
            (appt_id, diagnosis, medications.strip(), instructions.strip(), studies.strip(), follow_up.strip(), now),
        )
        db.execute("UPDATE appointments SET status = 'completed', finished_at = ? WHERE id = ?", (now, appt_id))
        notify(db, appt["patient_id"],
               f"Your visit with {appt['doctor_name']} is complete. Your prescription and next steps are in "
               "the app. How did it go? Please rate your visit.", "prescription", appt_id, now)
    return appt


def get_prescription(db, appt_id):
    return db.execute("SELECT * FROM prescriptions WHERE appointment_id = ?", (appt_id,)).fetchone()


def patient_prescriptions(db, patient_id):
    return db.execute(
        "SELECT pr.*, a.start_at, du.name AS doctor_name, d.specialty FROM prescriptions pr"
        " JOIN appointments a ON a.id = pr.appointment_id JOIN doctors d ON d.id = a.doctor_id"
        " JOIN users du ON du.id = d.user_id WHERE a.patient_id = ? ORDER BY a.start_at DESC",
        (patient_id,),
    ).fetchall()


def patient_visit_history(db, patient_id, before_appt_id):
    """Earlier completed visits at the clinic, for the doctor's context during a consult."""
    return db.execute(
        "SELECT a.start_at, du.name AS doctor_name, d.specialty, pr.diagnosis, pr.medications"
        " FROM appointments a JOIN doctors d ON d.id = a.doctor_id JOIN users du ON du.id = d.user_id"
        " LEFT JOIN prescriptions pr ON pr.appointment_id = a.id"
        " WHERE a.patient_id = ? AND a.status = 'completed' AND a.id != ? ORDER BY a.start_at DESC LIMIT 5",
        (patient_id, before_appt_id),
    ).fetchall()


def patient_payments(db, patient_id):
    return db.execute(
        "SELECT pay.*, du.name AS doctor_name, a.start_at FROM payments pay"
        " JOIN appointments a ON a.id = pay.appointment_id JOIN doctors d ON d.id = a.doctor_id"
        " JOIN users du ON du.id = d.user_id WHERE pay.patient_id = ? ORDER BY pay.created_at DESC, pay.id DESC",
        (patient_id,),
    ).fetchall()


# --- Surveys --------------------------------------------------------------------------------
def get_survey(db, appt_id, rater_role):
    return db.execute("SELECT * FROM surveys WHERE appointment_id = ? AND rater_role = ?",
                      (appt_id, rater_role)).fetchone()


def submit_survey(db, appt, rater_role, rating, comment, now):
    """Patient rates the doctor, or doctor rates the patient, once per completed visit."""
    if appt["status"] != "completed":
        raise RuleError("You can rate a visit once it is finished.")
    try:
        rating = int(rating)
    except (TypeError, ValueError):
        rating = 0
    if not 1 <= rating <= 5:
        raise RuleError("Please choose a rating from 1 to 5 stars.")
    try:
        with transaction(db):
            db.execute("INSERT INTO surveys (appointment_id, rater_role, rating, comment, created_at)"
                       " VALUES (?,?,?,?,?)", (appt["id"], rater_role, rating, (comment or "").strip()[:1000], now))
    except sqlite3.IntegrityError:
        raise RuleError("You have already rated this visit. Thank you!") from None


def patient_rating(db, patient_id):
    return db.execute(
        "SELECT ROUND(AVG(s.rating), 1) AS avg, COUNT(*) AS n FROM surveys s"
        " JOIN appointments a ON a.id = s.appointment_id WHERE a.patient_id = ? AND s.rater_role = 'doctor'",
        (patient_id,),
    ).fetchone()
