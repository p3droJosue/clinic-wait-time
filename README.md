# Clinic Wait Time

A Python web app, built from the *Clinic Wait Time Project* brief, that helps patients and doctors handle
appointments. Patients book and pay in a few taps and follow their live wait time. The front desk checks
them in. Doctors see who has arrived and get a timed guide that takes each visit from opening to closing,
ending with a prescription that goes straight to the patient's app.

Built with Flask and SQLite. It needs nothing beyond Flask and the Python standard library, and runs on any
phone browser: there is nothing to install.

## Run it

```bash
pip install -r requirements.txt
python run.py --reset-demo
```

Open <http://127.0.0.1:5050>. `--reset-demo` loads fresh demo data built around the current time,
so the waiting room is busy right away. Leave it off to keep your data between runs.

| Role | Email | Password |
|---|---|---|
| Patient | `maria@clinic.test` | `demo1234` |
| Front desk | `desk@clinic.test` | `demo1234` |
| Doctor | `daniel.ruiz@clinic.test` | `demo1234` |

Dr. Daniel Ruiz works 07:00–22:00 every day in the demo so there's always a live day to look at.
All people in the demo data are fictional.

Run the tests:

```bash
python -m pytest
```

## What each person gets

**Patients**
- Sign up with name, email and password (phone optional).
- Find a doctor by specialty or name. Each doctor shows their rating, fee and a **one-tap button for the
  next free time**; the calendar shows the next 14 days of free slots.
- Confirm and pay in one step (demo payment, see below). The doctor is alerted about the new booking.
- **Reminder the day before** (26 h ahead, so it arrives while rescheduling is still free).
- **Live wait card** on the day: expected start, minutes of delay, patients ahead, and once checked in,
  "~12 min, 1 patient ahead of you". It refreshes every 15 seconds and pops up an alert when the doctor calls you.
- Reschedule or cancel: free with 24 h notice; after that a 50 % fee (shown before confirming).
- Prescription, medicines, studies to do and follow-up appear in the app as soon as the doctor finishes.
- Rate each visit. History across all doctors and every payment and refund, on one page.

**Front desk**
- Today's arrivals for every doctor, with a search box and each doctor's status (who's in the room,
  how many are waiting, minutes behind).
- **Check in** is only enabled inside the window: from 30 min before the appointment to 5 min after.
  Past that, the appointment is marked missed and the next patient can go in.

**Doctors**
- Today's panel: waiting room, still to arrive, seen, missed, cancelled, minutes behind schedule, and an
  alerts feed (check-ins, bookings, reschedules, cancellations, no-shows). Pop-up alert when someone checks in.
- **Call in the next patient** with one button.
- **Consult guide**: a timer with five phases sized to the visit length. Each phase has short prompts that
  keep the patient at the centre (open the visit, listen and take the history, examine and review studies,
  explain and agree on a plan, close the visit), with checkpoint pop-ups and a warning when it's time to close.
- **Finish consult** saves the prescription, sends it to the patient's app and asks both sides to rate the visit.
- Earlier visits at the clinic and the patient's rating, for context.

## The brief's "done" statements, and the tests that check them

Every statement is a test in [tests/test_acceptance.py](tests/test_acceptance.py) (23 tests, all passing).

| # | Statement from the brief | Test(s) |
|---|---|---|
| 1 | A patient with a basic smartphone can schedule an appointment in less than 1 min. | `test_new_patient_signs_up_books_and_pays_in_four_taps` books and pays in 4 page loads on phone-ready pages, plus the slot and double-booking tests |
| 2 | Check-in at the front desk before the appointment, fee for late cancellation; the doctor tracks the waiting list and knows when to close. | `test_checkin_opens_30_minutes_before_the_appointment`, `test_after_the_5_minute_tolerance_…`, `test_doctor_is_notified_when_a_patient_checks_in_…`, `test_cancelling_within_24h_keeps_a_late_cancellation_fee`, `test_consult_guide_…` |
| 3 | When the doctor clicks finish, the prescription and treatment are in the app. | `test_finishing_the_consult_puts_the_prescription_in_the_patient_app` |
| 4 | After the consult, patient and doctor rate each other. | `test_patient_and_doctor_rate_each_other_once_after_the_visit` |
| 5 | One dashboard with past visits across doctors and the ones to come. | `test_dashboard_shows_history_across_doctors_and_upcoming_visits` |

Also tested: the reminder timing, free vs. paid reschedule and cancel, the live wait estimate when the doctor
runs late, one consult at a time, the demo data for all three roles, and privacy (patients only see their own
visits, each role only reaches its own pages, forms need a security token, login never redirects off-site).

## Decisions I made where the brief was open or contradictory

- **Part 1 vs. Part 2 numbers.** Part 1 says check-in within 15 min and a fee within 2 h; the Part 2 technical
  spec says check-in opens 30 min before with 5 min tolerance, and free changes up to 24 h before. I followed
  Part 2. All of these are constants at the top of [clinic/services.py](clinic/services.py).
- **Late fee amount.** The brief doesn't give one; I used 50 % of the consultation fee. A missed appointment
  keeps the whole fee.
- **No location access.** Part 1 worried about needing the patient's location. Because check-in happens at the
  front desk, the app never asks for it.
- **Payments are a demo ledger.** Booking records a payment with a `DEMO-` reference, cancellations record
  refunds, late changes record a fee. No card details are collected and no money moves. A real payment
  provider would plug in at `_record_payment` in `services.py`.
- **Alerts are in-app.** Reminders and notifications appear in the app and as pop-ups. Email or SMS would
  hook into `notify()` in `services.py`.
- **Wait estimate.** The consult in progress is assumed to run to its planned end (or 2 more minutes if it's
  already over); everyone else is seen in appointment order and never before their booked time.

## How it's built

```
run.py                  start the server (--reset-demo, --port, --debug)
clinic/
  services.py           all clinic rules: slots, booking, fees, check-in, no-shows, reminders, queue, consults
  consult_script.py     the five-phase consult guide
  schema.sql            database tables
  db.py                 SQLite connection and transactions
  seed.py               demo data around the current time
  auth.py, patient.py, desk.py, doctor.py, common.py   pages for each role
  templates/, static/   HTML, CSS and a small script for live refresh, pop-ups and the consult timer
tests/                  acceptance tests with a controllable clock
```

- Every rule takes the current time as an argument, so tests can check "09:29" and "24 h before" exactly.
- Booking runs inside a write-locked transaction, so two people can't take the same slot.
- No-shows and reminders are applied on each request. For a quiet clinic, also run `flask --app clinic housekeeping`
  every few minutes from cron.
- Passwords are hashed, forms carry a security token, and session cookies are HTTP-only.
  Set `CLINIC_SECRET_KEY` in production (otherwise a random key is kept in `instance/secret_key`).

## Not built yet

- Real payments, email/SMS reminders.
- An admin screen to add doctors and change their hours (today: `clinic/seed.py` or the database).
- A production setup (a WSGI server such as gunicorn behind HTTPS, and backups of `instance/clinic.sqlite3`).
- Login rate limiting and password reset.
