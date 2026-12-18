"""Acceptance tests: the five "done" statements from the brief (Part 1, Deliverable 3) and the
rules from the technical spec (Part 2). Each test name is a statement a stranger can check.

The clock is controlled by the test, so "09:29" and "24 hours before" are exact.
Monday 4 January 2027, 08:00 is the starting time. Dr. Carla Cardio works Mon-Fri 09:00-17:00
with 30-minute visits at $80; Dr. Tom Trauma works Mon-Fri 09:00-13:00 with 20-minute visits.
"""
from datetime import timedelta

import pytest

from clinic import services as s
from clinic.consult_script import plan_for
from conftest import MONDAY_8AM, links_of, text_of

MON = MONDAY_8AM.date()
AT = lambda day_offset, hh, mm=0: MONDAY_8AM.replace(hour=hh, minute=mm) + timedelta(days=day_offset)  # noqa: E731


def book(db, ids, patient, doctor, start, clock):
    return s.book_appointment(db, ids[patient], ids[doctor], start, "", clock())


def status(db, appt_id):
    return s.get_appointment(db, appt_id)["status"]


def payments(db, appt_id):
    return [(p["kind"], p["amount"]) for p in
            db.execute("SELECT kind, amount FROM payments WHERE appointment_id = ? ORDER BY id", (appt_id,))]


def complete_visit(db, ids, patient, doctor, start, clock, diagnosis="Seasonal allergy"):
    appt_id = book(db, ids, patient, doctor, start, clock)
    clock.set(start - timedelta(minutes=10))
    s.check_in(db, appt_id, clock())
    clock.set(start)
    s.start_consult(db, appt_id, ids[doctor], clock())
    clock.set(start + timedelta(minutes=25))
    s.finish_consult(db, appt_id, ids[doctor], clock(), diagnosis, "Cetirizine 10 mg nightly", "", "Allergy panel")
    return appt_id


# --- 1. A patient with a basic smartphone can schedule an appointment in less than 1 minute ---

def test_new_patient_signs_up_books_and_pays_in_four_taps(browser, db):
    b = browser()
    page = b.get("/register")
    assert 'name="viewport"' in page.get_data(as_text=True), "pages must be phone-friendly"
    r = b.post("/register", {"name": "Rosa Nueva", "email": "rosa@test.example", "password": "long-enough-1"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/patient/doctors")

    b.requests = 0
    listing = b.get("/patient/doctors?specialty=Cardiology")                       # tap 1: pick specialty
    assert "Book today 09:00" in text_of(listing), "next free slot is offered as one button"
    doctor_id = db.execute("SELECT id FROM doctors WHERE specialty = 'Cardiology'").fetchone()[0]
    confirm = b.get(f"/patient/book?doctor_id={doctor_id}&start=2027-01-04T09:00:00")  # tap 2: that slot
    assert "Confirm and pay $80.00" in text_of(confirm)
    done = b.post("/patient/book", {"doctor_id": doctor_id, "start": "2027-01-04T09:00:00"})  # tap 3: pay
    assert done.status_code == 302
    page = text_of(b.get(done.headers["Location"]))                                    # tap 4: confirmation
    assert b.requests == 4
    assert "Booked" in page and "$80.00" in page and "DEMO-" in page


def test_calendar_only_offers_free_future_slots_in_working_hours(browser, db, ids, clock):
    book(db, ids, "ben", "cardio", AT(0, 9), clock)
    html = links_of(browser("ana").get(f"/patient/doctors/{ids['cardio']}?date=2027-01-04"))
    assert "start=2027-01-04T09:30:00" in html, "page lists slots"
    assert "start=2027-01-04T09:00:00" not in html, "taken slot is hidden"
    assert "start=2027-01-04T09:30:00" in html
    assert "start=2027-01-04T16:30:00" in html and "start=2027-01-04T17:00:00" not in html

    clock.set(AT(0, 12, 10))
    html = links_of(browser("ana").get(f"/patient/doctors/{ids['cardio']}?date=2027-01-04"))
    assert "start=2027-01-04T12:00:00" not in html and "start=2027-01-04T12:30:00" in html
    saturday = s.available_slots(db, s.get_doctor(db, ids["cardio"]), MON + timedelta(days=5), clock())
    assert saturday == []


def test_a_slot_cannot_be_booked_twice(browser, db, ids, clock):
    book(db, ids, "ben", "cardio", AT(0, 9), clock)
    r = browser("ana").post("/patient/book", {"doctor_id": ids["cardio"], "start": "2027-01-04T09:00:00"},
                            follow_redirects=True)
    assert "no longer available" in text_of(r)
    count = db.execute("SELECT COUNT(*) FROM appointments WHERE start_at = '2027-01-04 09:00:00'").fetchone()[0]
    assert count == 1


def test_a_patient_cannot_hold_two_appointments_at_the_same_time(db, ids, clock):
    book(db, ids, "ana", "cardio", AT(0, 10), clock)
    with pytest.raises(s.RuleError, match="another appointment"):
        book(db, ids, "ana", "trauma", AT(0, 10, 20), clock)


# --- Reminder one day before, while rescheduling is still free --------------------------------

def test_reminder_arrives_the_day_before_while_rescheduling_is_still_free(db, ids, clock):
    appt_id = book(db, ids, "ana", "cardio", AT(2, 10), clock)          # Wednesday 10:00
    assert s.run_housekeeping(db, clock())["reminders"] == 0
    clock.set(AT(1, 7, 59))
    assert s.run_housekeeping(db, clock())["reminders"] == 0
    clock.set(AT(1, 8, 0))                                               # Tuesday 08:00, 26 h before
    assert s.run_housekeeping(db, clock())["reminders"] == 1
    assert s.run_housekeeping(db, clock())["reminders"] == 0, "only one reminder"
    note = db.execute("SELECT message FROM notifications WHERE appointment_id = ? AND kind = 'reminder'",
                      (appt_id,)).fetchone()["message"]
    assert "tomorrow at 10:00" in note
    assert "Reschedule free until today at 10:00" in note


# --- Reschedule and cancel: free with 24 h notice, a fee after that ---------------------------

def test_rescheduling_24h_or_more_ahead_is_free(browser, db, ids, clock):
    appt_id = book(db, ids, "ana", "cardio", AT(2, 10), clock)
    r = browser("ana").post(f"/patient/appointments/{appt_id}/reschedule/confirm",
                            {"start": AT(3, 11).isoformat()}, follow_redirects=True)
    assert "Rescheduled to" in text_of(r)
    appt = s.get_appointment(db, appt_id)
    assert appt["start_at"] == AT(3, 11) and appt["reschedule_count"] == 1
    assert payments(db, appt_id) == [("consult", 80.0)]


def test_rescheduling_within_24h_charges_the_late_change_fee(browser, db, ids, clock):
    appt_id = book(db, ids, "ana", "cardio", AT(1, 10), clock)
    clock.set(AT(0, 10, 1))                                              # 23 h 59 min before
    confirm = browser("ana").get(f"/patient/appointments/{appt_id}/reschedule/confirm?start={AT(1, 15).isoformat()}")
    assert "$40.00 late-change fee" in text_of(confirm), "fee is shown before confirming"
    s.reschedule_appointment(db, appt_id, ids["ana"], AT(1, 15), clock())
    assert payments(db, appt_id) == [("consult", 80.0), ("late_change_fee", 40.0)]


def test_cancelling_24h_or_more_ahead_refunds_everything(browser, db, ids, clock):
    appt_id = book(db, ids, "ana", "cardio", AT(1, 8 + 1), clock)       # Tuesday 09:00, 25 h ahead
    r = browser("ana").post(f"/patient/appointments/{appt_id}/cancel", follow_redirects=True)
    assert "Refund: $80.00" in text_of(r)
    assert status(db, appt_id) == "cancelled"
    assert payments(db, appt_id) == [("consult", 80.0), ("refund", -80.0)]
    slot_free = AT(1, 9) in s.available_slots(db, s.get_doctor(db, ids["cardio"]), AT(1, 9).date(), clock())
    assert slot_free, "the slot opens up for someone else"


def test_cancelling_within_24h_keeps_a_late_cancellation_fee(db, ids, clock):
    appt_id = book(db, ids, "ana", "cardio", AT(0, 15), clock)
    clock.set(AT(0, 12))
    terms = s.cancel_appointment(db, appt_id, ids["ana"], clock())
    assert terms["fee"] == 40.0 and terms["refund"] == 40.0
    assert payments(db, appt_id) == [("consult", 80.0), ("refund", -40.0)]


# --- 2. Check-in at the front desk; the doctor tracks the waiting list ------------------------

def test_checkin_opens_30_minutes_before_the_appointment(browser, db, ids, clock):
    appt_id = book(db, ids, "ana", "cardio", AT(0, 10), clock)
    desk = browser("desk")
    clock.set(AT(0, 9, 29))
    r = desk.post(f"/desk/appointments/{appt_id}/checkin", follow_redirects=True)
    assert "opens at 09:30" in text_of(r) and status(db, appt_id) == "scheduled"
    clock.set(AT(0, 9, 30))
    r = desk.post(f"/desk/appointments/{appt_id}/checkin", follow_redirects=True)
    assert "is checked in" in text_of(r) and status(db, appt_id) == "checked_in"


def test_after_the_5_minute_tolerance_the_slot_is_missed_and_the_next_patient_goes_in(browser, db, ids, clock):
    ana = book(db, ids, "ana", "cardio", AT(0, 10), clock)
    ben = book(db, ids, "ben", "cardio", AT(0, 10, 30), clock)
    clock.set(AT(0, 10, 1))
    s.check_in(db, ben, clock())
    clock.set(AT(0, 10, 5))                            # 10:05 is still inside the tolerance...
    assert s.checkin_state(s.get_appointment(db, ana), clock()) == "open"
    clock.set(AT(0, 10, 5).replace(second=1))          # ...10:05:01 is not
    desk = browser("desk")
    r = desk.post(f"/desk/appointments/{ana}/checkin", follow_redirects=True)
    assert status(db, ana) == "no_show"
    assert "can't be checked in" in text_of(r)

    doctor = browser("cardio_user")
    r = doctor.post("/doctor/call-next")
    assert r.headers["Location"].endswith(f"/doctor/appointments/{ben}")
    assert status(db, ben) == "in_progress"
    alerts = [n["message"] for n in db.execute("SELECT message FROM notifications WHERE user_id = ?",
                                                (ids["cardio_user"],))]
    assert any(m.startswith("No-show: Ana Patient") for m in alerts)


def test_doctor_is_notified_when_a_patient_checks_in_and_sees_the_waiting_room(browser, db, ids, clock):
    appt_id = book(db, ids, "ana", "cardio", AT(0, 10), clock)
    doctor = browser("cardio_user")
    last_seen = doctor.get("/notifications/poll").get_json()["items"][-1]["id"]
    clock.set(AT(0, 9, 35))
    browser("desk").post(f"/desk/appointments/{appt_id}/checkin")

    new = doctor.get(f"/notifications/poll?after={last_seen}").get_json()["items"]
    assert [n["message"] for n in new] == ["Ana Patient checked in for 10:00. 1 patient in the waiting room."]
    panel = text_of(doctor.get("/doctor/"))
    assert "1 waiting" in panel and "Call in Ana" in panel


def test_patient_sees_a_live_wait_estimate_that_reflects_delays(browser, db, ids, clock):
    ben = book(db, ids, "ben", "cardio", AT(0, 10), clock)
    ana = book(db, ids, "ana", "cardio", AT(0, 10, 30), clock)
    clock.set(AT(0, 10, 0))
    s.check_in(db, ben, clock())
    s.check_in(db, ana, clock())
    clock.set(AT(0, 10, 10))
    s.start_consult(db, ben, ids["cardio"], clock())                    # started 10 minutes late

    clock.set(AT(0, 10, 20))
    card = text_of(browser("ana").get(f"/patient/appointments/{ana}/wait"))
    assert "~20 min" in card                       # Ben's visit should end at 10:40
    assert "called at about 10:40" in card
    assert "1 patient ahead of you" in card
    assert "running 10 min behind" in card

    clock.set(AT(0, 10, 45))                       # Ben's visit is over time
    assert s.wait_info(db, s.get_appointment(db, ana), clock())["wait_min"] == 2


def test_doctor_cannot_run_two_consults_at_once(db, ids, clock):
    ana = book(db, ids, "ana", "cardio", AT(0, 10), clock)
    ben = book(db, ids, "ben", "cardio", AT(0, 10, 30), clock)
    clock.set(AT(0, 10, 0))
    s.check_in(db, ana, clock())
    s.check_in(db, ben, clock())
    s.start_consult(db, ana, ids["cardio"], clock())
    with pytest.raises(s.RuleError, match="Finish your current consultation"):
        s.start_consult(db, ben, ids["cardio"], clock())


def test_consult_guide_takes_the_doctor_from_opening_to_closing_on_time(browser, db, ids, clock):
    appt_id = book(db, ids, "ana", "cardio", AT(0, 10), clock)
    clock.set(AT(0, 9, 55))
    s.check_in(db, appt_id, clock())
    s.start_consult(db, appt_id, ids["cardio"], clock())
    clock.set(AT(0, 10, 7))
    page = browser("cardio_user").get(f"/doctor/appointments/{appt_id}").get_data(as_text=True)
    for name in ["Open the visit", "Listen and take the history", "Examine and review studies",
                 "Explain and agree on a plan", "Close the visit"]:
        assert name in page
    assert 'data-total-seconds="1800"' in page and 'data-elapsed-seconds="720"' in page

    plan = plan_for(30)
    assert plan[0]["start"] == 0 and plan[-1]["end"] == 1800
    assert all(a["end"] == b["start"] for a, b in zip(plan, plan[1:])), "phases are back to back"


# --- 3. When the consult finishes, the prescription and treatment are in the patient's app ----

def test_finishing_the_consult_puts_the_prescription_in_the_patient_app(browser, db, ids, clock):
    appt_id = book(db, ids, "ana", "cardio", AT(0, 10), clock)
    clock.set(AT(0, 9, 50))
    s.check_in(db, appt_id, clock())
    doctor = browser("cardio_user")
    doctor.post(f"/doctor/appointments/{appt_id}/start")
    clock.set(AT(0, 10, 25))

    r = doctor.post(f"/doctor/appointments/{appt_id}/finish", {"diagnosis": " "}, follow_redirects=True)
    assert "Please write a diagnosis" in text_of(r) and status(db, appt_id) == "in_progress"

    r = doctor.post(f"/doctor/appointments/{appt_id}/finish", {
        "diagnosis": "Stage 1 hypertension", "medications": "Losartan 50 mg every morning",
        "instructions": "Less salt", "studies": "Lipid panel", "follow_up": "Back in 6 weeks"})
    assert r.headers["Location"].endswith(f"/doctor/appointments/{appt_id}/survey")
    assert status(db, appt_id) == "completed"

    ana = browser("ana")
    dashboard = text_of(ana.get("/patient/"))
    assert "Stage 1 hypertension" in dashboard and "Losartan 50 mg every morning" in dashboard
    detail = text_of(ana.get(f"/patient/appointments/{appt_id}"))
    assert "Prescription and next steps" in detail and "Lipid panel" in detail and "Back in 6 weeks" in detail


# --- 4. After the consult, patient and doctor rate each other ---------------------------------

def test_patient_and_doctor_rate_each_other_once_after_the_visit(browser, db, ids, clock):
    not_yet = book(db, ids, "ana", "cardio", AT(2, 10), clock)
    ana = browser("ana")
    r = ana.post(f"/patient/appointments/{not_yet}/survey", {"rating": 5}, follow_redirects=True)
    assert "once it is finished" in text_of(r)

    appt_id = complete_visit(db, ids, "ana", "cardio", AT(0, 11), clock)
    assert "How was your visit with" in text_of(ana.get("/patient/"))

    ana.post(f"/patient/appointments/{appt_id}/survey", {"rating": 5, "comment": "Right on time"})
    browser("cardio_user").post(f"/doctor/appointments/{appt_id}/survey", {"rating": 4})
    again = ana.post(f"/patient/appointments/{appt_id}/survey", {"rating": 1}, follow_redirects=True)
    assert "already rated" in text_of(again)

    assert s.get_survey(db, appt_id, "patient")["rating"] == 5
    assert s.get_survey(db, appt_id, "doctor")["rating"] == 4
    assert "How was your visit with" not in text_of(ana.get("/patient/"))
    assert "★ 5.0" in text_of(ana.get("/patient/doctors"))


# --- 5. One dashboard with past visits across doctors and the ones to come --------------------

def test_dashboard_shows_history_across_doctors_and_upcoming_visits(browser, db, ids, clock):
    complete_visit(db, ids, "ana", "cardio", AT(0, 11), clock)
    clock.set(AT(0, 12))
    cancelled = book(db, ids, "ana", "trauma", AT(3, 9), clock)
    s.cancel_appointment(db, cancelled, ids["ana"], clock())
    book(db, ids, "ana", "cardio", AT(7, 10), clock)

    page = text_of(browser("ana").get("/patient/"))
    upcoming, history = page.split("History", 1)
    assert "Dr. Carla Cardio" in upcoming and "Mon 11 Jan · 10:00" in upcoming
    assert "Dr. Tom Trauma" in history and "Cancelled" in history
    assert "Dr. Carla Cardio" in history and "Completed" in history
    assert "Payments" in page and "-$60.00" in page


# --- Privacy and security ---------------------------------------------------------------------

def test_patients_only_see_and_change_their_own_appointments(browser, db, ids, clock):
    appt_id = book(db, ids, "ana", "cardio", AT(2, 10), clock)
    ben = browser("ben")
    assert ben.get(f"/patient/appointments/{appt_id}").status_code == 404
    assert ben.post(f"/patient/appointments/{appt_id}/cancel").status_code == 404
    assert status(db, appt_id) == "scheduled"


def test_each_role_only_reaches_its_own_pages(browser):
    assert browser().get("/patient/").status_code == 302          # logged out: sent to log in
    patient, desk, doctor = browser("ana"), browser("desk"), browser("cardio_user")
    assert patient.get("/doctor/").status_code == 403
    assert patient.get("/desk/").status_code == 403
    assert desk.get("/patient/").status_code == 403               # the desk can't read prescriptions
    assert desk.get("/doctor/").status_code == 403
    assert doctor.get("/desk/").status_code == 403


def test_forms_without_the_security_token_are_rejected(app):
    client = app.test_client()
    r = client.post("/login", data={"email": "ana@test.example", "password": "x"})
    assert r.status_code == 400


def test_login_never_redirects_to_another_site(browser):
    b = browser()
    r = b.post("/login?next=https://evil.example/", {"email": "ana@test.example", "password": "test-pass-123"})
    assert r.headers["Location"].endswith("/patient/")


# --- Demo data ----------------------------------------------------------------------------------

def test_demo_clinic_day_works_for_all_three_roles(tmp_path):
    from datetime import datetime

    from clinic import create_app
    from clinic.seed import DEMO_PASSWORD

    fixed = datetime(2027, 1, 4, 15, 0)
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "demo.sqlite3"), "SECRET_KEY": "t",
                      "NOW_FUNC": lambda: fixed})

    def login(email):
        client = app.test_client()
        with client.session_transaction() as session:
            session["csrf_token"] = "t"
        r = client.post("/login", data={"email": email, "password": DEMO_PASSWORD, "csrf_token": "t"})
        assert r.status_code == 302
        return client

    maria = text_of(login("maria@clinic.test").get("/patient/"))
    assert "Dr. Daniel Ruiz" in maria and "Expected start" in maria and "Your treatment" in maria

    desk = text_of(login("desk@clinic.test").get("/desk/"))
    assert "María López" in desk and "Check in" in desk

    doctor = login("daniel.ruiz@clinic.test")
    panel = text_of(doctor.get("/doctor/"))
    assert "Jorge Navarro" in panel and "Valeria Soto" in panel and "Open consult" in panel
    with app.app_context():
        from clinic.db import get_db
        jorge = get_db().execute("SELECT id FROM appointments WHERE status = 'in_progress'").fetchone()[0]
    assert "Consult guide" in text_of(doctor.get(f"/doctor/appointments/{jorge}"))
