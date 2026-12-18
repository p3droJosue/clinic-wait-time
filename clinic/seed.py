"""Demo data: six doctors, a front desk account, patients with history, and a live clinic day
for Dr. Daniel Ruiz built around the current time, so the waiting room is busy right away.

All people here are fictional. All demo accounts use the password in DEMO_PASSWORD.
"""
import secrets
from datetime import timedelta

from werkzeug.security import generate_password_hash

from .db import drop_all, init_schema, transaction

DEMO_PASSWORD = "demo1234"
PATIENT_EMAIL = "maria@clinic.test"
DESK_EMAIL = "desk@clinic.test"
DOCTOR_EMAIL = "daniel.ruiz@clinic.test"

# name, email, specialty, bio, room, fee, slot minutes, work start, work end, work days (Mon=0)
DOCTORS = [
    ("Dr. Ana Morales", "ana.morales@clinic.test", "Cardiology",
     "Heart health, blood pressure and preventive check-ups.", "Room 101", 80, 30, "08:00", "18:00", "0,1,2,3,4"),
    ("Dr. Luis Herrera", "luis.herrera@clinic.test", "Traumatology",
     "Bones, joints and sports injuries.", "Room 102", 75, 30, "09:00", "18:00", "0,1,2,3,4,5"),
    ("Dr. Sofía Castro", "sofia.castro@clinic.test", "Dermatology",
     "Skin, hair and nails. Mole checks.", "Room 103", 70, 20, "08:00", "16:00", "0,1,2,3,4"),
    ("Dr. Daniel Ruiz", DOCTOR_EMAIL, "General Medicine",
     "Check-ups, everyday illnesses and reading your lab results.", "Room 104", 50, 20, "07:00", "22:00",
     "0,1,2,3,4,5,6"),
    ("Dr. Elena Vargas", "elena.vargas@clinic.test", "Pediatrics",
     "Children from newborns to teens.", "Room 105", 60, 30, "08:00", "14:00", "0,1,2,3,4"),
    ("Dr. Marco Díaz", "marco.diaz@clinic.test", "Endocrinology",
     "Diabetes, thyroid and hormones.", "Room 106", 85, 30, "10:00", "19:00", "1,2,3,4,5"),
]

OTHER_PATIENTS = [
    ("Carlos Méndez", "carlos@clinic.test"),
    ("Lucía Fernández", "lucia@clinic.test"),
    ("Jorge Navarro", "jorge@clinic.test"),
    ("Valeria Soto", "valeria@clinic.test"),
    ("Andrés Pineda", "andres@clinic.test"),
    ("Camila Rojas", "camila@clinic.test"),
]


def _next_workday(day, work_days):
    while str(day.weekday()) not in work_days.split(","):
        day += timedelta(days=1)
    return day


def seed_demo(db, now):
    password_hash = generate_password_hash(DEMO_PASSWORD)
    base = now.replace(second=0, microsecond=0)
    doctors = {}

    with transaction(db):
        def user(name, email, role, phone=None, created=None):
            return db.execute(
                "INSERT INTO users (name, email, phone, password_hash, role, created_at) VALUES (?,?,?,?,?,?)",
                (name, email, phone, password_hash, role, created or base - timedelta(days=90)),
            ).lastrowid

        def note(user_id, message, kind, appt_id, at, read=0):
            db.execute(
                "INSERT INTO notifications (user_id, appointment_id, kind, message, created_at, is_read)"
                " VALUES (?,?,?,?,?,?)", (user_id, appt_id, kind, message, at, read))

        def appt(patient, specialty, start, status, reason="", checked_in=None, started=None, finished=None,
                 cancelled=None, reminder_sent=0, created=None):
            doc = doctors[specialty]
            created = created or start - timedelta(days=5)
            appt_id = db.execute(
                "INSERT INTO appointments (patient_id, doctor_id, start_at, end_at, reason, status, paid_amount,"
                " reminder_sent, created_at, checked_in_at, started_at, finished_at, cancelled_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (patient, doc["id"], start, start + timedelta(minutes=doc["slot"]), reason, status, doc["fee"],
                 reminder_sent, created, checked_in, started, finished, cancelled),
            ).lastrowid
            pay(appt_id, patient, "consult", doc["fee"], f"Consultation with {doc['name']}", created)
            return appt_id

        def pay(appt_id, patient, kind, amount, text, at):
            db.execute(
                "INSERT INTO payments (appointment_id, patient_id, kind, amount, reference, note, created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (appt_id, patient, kind, amount, "DEMO-" + secrets.token_hex(4).upper(), text, at))

        def rx(appt_id, at, diagnosis, medications="", instructions="", studies="", follow_up=""):
            db.execute(
                "INSERT INTO prescriptions (appointment_id, diagnosis, medications, instructions, studies,"
                " follow_up, created_at) VALUES (?,?,?,?,?,?,?)",
                (appt_id, diagnosis, medications, instructions, studies, follow_up, at))

        def survey(appt_id, role, rating, comment, at):
            db.execute("INSERT INTO surveys (appointment_id, rater_role, rating, comment, created_at)"
                       " VALUES (?,?,?,?,?)", (appt_id, role, rating, comment, at))

        # People
        for name, email, specialty, bio, room, fee, slot, start, end, days in DOCTORS:
            uid = user(name, email, "doctor")
            did = db.execute(
                "INSERT INTO doctors (user_id, specialty, bio, room, fee, slot_minutes, work_start, work_end,"
                " work_days) VALUES (?,?,?,?,?,?,?,?,?)",
                (uid, specialty, bio, room, fee, slot, start, end, days)).lastrowid
            doctors[specialty] = {"id": did, "user": uid, "name": name, "fee": fee, "slot": slot, "days": days}
        user("Front Desk", DESK_EMAIL, "frontdesk")
        maria = user("María López", PATIENT_EMAIL, "patient", "+1 555 0100")
        p = {name.split()[0]: user(name, email, "patient") for name, email in OTHER_PATIENTS}
        ruiz = doctors["General Medicine"]["user"]

        # Today, Dr. Ruiz (20-minute slots): two seen, one in the room, one waiting, two still to come.
        a = appt(p["Carlos"], "General Medicine", base - timedelta(minutes=70), "completed", "Sore throat",
                 checked_in=base - timedelta(minutes=76), started=base - timedelta(minutes=68),
                 finished=base - timedelta(minutes=49), reminder_sent=1)
        rx(a, base - timedelta(minutes=49), "Viral pharyngitis", "Ibuprofen 400 mg every 8 h with food, 3 days",
           "Warm fluids, rest. Come back if fever lasts more than 3 days.")
        survey(a, "patient", 5, "On time and very kind.", base - timedelta(minutes=40))
        a = appt(p["Lucía"], "General Medicine", base - timedelta(minutes=45), "completed", "Lab results review",
                 checked_in=base - timedelta(minutes=52), started=base - timedelta(minutes=46),
                 finished=base - timedelta(minutes=27), reminder_sent=1)
        rx(a, base - timedelta(minutes=27), "Low vitamin D", "Vitamin D3 2,000 IU daily",
           "15 minutes of sun a day when possible.", "Repeat vitamin D level in 3 months")
        survey(a, "patient", 4, "", base - timedelta(minutes=20))
        a = appt(p["Jorge"], "General Medicine", base - timedelta(minutes=15), "in_progress", "Lower back pain",
                 checked_in=base - timedelta(minutes=21), started=base - timedelta(minutes=12), reminder_sent=1)
        a = appt(p["Valeria"], "General Medicine", base + timedelta(minutes=5), "checked_in", "Annual check-up",
                 checked_in=base - timedelta(minutes=8), reminder_sent=1)
        note(ruiz, f"Valeria Soto checked in for {base + timedelta(minutes=5):%H:%M}. 1 patient in the waiting room.",
             "checkin", a, base - timedelta(minutes=8))
        today = appt(maria, "General Medicine", base + timedelta(minutes=25), "scheduled",
                     "Interpret my blood test results", reminder_sent=1, created=base - timedelta(days=2))
        note(maria, f"Booked and paid: Dr. Daniel Ruiz, {base + timedelta(minutes=25):%a %d %b at %H:%M}.",
             "booking", today, base - timedelta(days=2), read=1)
        note(maria, f"Reminder: Dr. Daniel Ruiz, tomorrow at {base + timedelta(minutes=25):%H:%M} (Room 104). "
             "Check-in opens 30 minutes before; please arrive 5 minutes early.",
             "reminder", today, base - timedelta(days=1))
        appt(p["Andrés"], "General Medicine", base + timedelta(minutes=45), "scheduled", "Blood pressure check",
             reminder_sent=1)
        a = appt(p["Camila"], "General Medicine", base + timedelta(minutes=65), "cancelled", "Headaches",
                 cancelled=base - timedelta(days=2))
        pay(a, p["Camila"], "refund", -50, "Full refund (cancelled 24 h or more ahead)", base - timedelta(days=2))
        cancel_at = base + timedelta(minutes=65)
        note(ruiz, f"Cancelled: Camila Rojas, {cancel_at:%a} {cancel_at.day} {cancel_at:%b} at {cancel_at:%H:%M}. "
             "The slot is free again.",
             "cancelled", a, base - timedelta(days=2), read=1)

        # María's history with other doctors
        day = (base - timedelta(days=45)).replace(hour=10, minute=0)
        a = appt(maria, "Cardiology", day, "completed", "Check-up: occasional palpitations",
                 checked_in=day - timedelta(minutes=9), started=day + timedelta(minutes=2),
                 finished=day + timedelta(minutes=30), reminder_sent=1)
        rx(a, day + timedelta(minutes=30), "Stage 1 hypertension; palpitations without arrhythmia on ECG",
           "Losartan 50 mg, one tablet every morning",
           "Cut down on salt, walk 30 minutes 5 days a week, and log your blood pressure at home.",
           "Lipid panel\nEchocardiogram", "Cardiology follow-up in about 6 weeks with your BP log")
        survey(a, "patient", 5, "Dr. Morales explained everything clearly.", day + timedelta(hours=2))
        survey(a, "doctor", 5, "Punctual and well prepared.", day + timedelta(hours=1))

        day = (base - timedelta(days=20)).replace(hour=11, minute=20)
        a = appt(maria, "Dermatology", day, "completed", "Mole on shoulder",
                 checked_in=day - timedelta(minutes=12), started=day, finished=day + timedelta(minutes=18),
                 reminder_sent=1)
        rx(a, day + timedelta(minutes=18), "Benign nevus (common mole), no warning signs",
           "SPF 50 sunscreen daily", "Check your skin monthly. Photograph the mole every 3 months.",
           "", "Skin check in 12 months")
        survey(a, "doctor", 4, "", day + timedelta(hours=1))
        note(maria, "Your visit with Dr. Sofía Castro is complete. Your prescription and next steps are in the app. "
             "How did it go? Please rate your visit.", "prescription", a, day + timedelta(minutes=18), read=1)

        day = (base - timedelta(days=12)).replace(hour=16, minute=0)
        a = appt(maria, "Traumatology", day, "cancelled", "Knee pain after running",
                 cancelled=day - timedelta(days=3))
        pay(a, maria, "refund", -75, "Full refund (cancelled 24 h or more ahead)", day - timedelta(days=3))

        follow_up = _next_workday((base + timedelta(days=6)).date(), doctors["Cardiology"]["days"])
        start = base.replace(year=follow_up.year, month=follow_up.month, day=follow_up.day, hour=10, minute=0)
        appt(maria, "Cardiology", start, "scheduled", "Follow-up: blood pressure log", created=base - timedelta(days=1))

        # Other patients' past visits (so doctors have ratings) and a few future bookings.
        for who, specialty, days_ago, stars, text in [
            ("Jorge", "Traumatology", 30, 4, "Helpful, a bit of a wait."),
            ("Valeria", "Pediatrics", 25, 5, "Wonderful with my son."),
            ("Andrés", "Endocrinology", 15, 4, ""),
            ("Camila", "Dermatology", 8, 5, "Quick and thorough."),
            ("Carlos", "Cardiology", 40, 5, "Very clear."),
        ]:
            day = (base - timedelta(days=days_ago)).replace(hour=12, minute=0)
            a = appt(p[who], specialty, day, "completed", checked_in=day - timedelta(minutes=10), started=day,
                     finished=day + timedelta(minutes=25), reminder_sent=1)
            rx(a, day + timedelta(minutes=25), "Routine review")
            survey(a, "patient", stars, text, day + timedelta(hours=3))

        busy_day = _next_workday((base + timedelta(days=1)).date(), doctors["Cardiology"]["days"])
        for who, hour in [("Lucía", 9), ("Andrés", 11)]:
            start = base.replace(year=busy_day.year, month=busy_day.month, day=busy_day.day, hour=hour, minute=0)
            appt(p[who], "Cardiology", start, "scheduled", created=base - timedelta(days=1))


def reset_demo(db, now):
    drop_all(db)
    init_schema(db)
    seed_demo(db, now)
