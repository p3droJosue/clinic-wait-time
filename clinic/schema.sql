-- Clinic Wait Time: database schema (SQLite).
-- Times are stored as local clinic time, 'YYYY-MM-DD HH:MM:SS'.

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    phone         TEXT,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('patient', 'doctor', 'frontdesk')),
    created_at    DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS doctors (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL UNIQUE REFERENCES users (id),
    specialty    TEXT NOT NULL,
    bio          TEXT,
    room         TEXT NOT NULL,
    fee          REAL NOT NULL,
    slot_minutes INTEGER NOT NULL DEFAULT 30,
    work_start   TEXT NOT NULL DEFAULT '09:00',
    work_end     TEXT NOT NULL DEFAULT '17:00',
    work_days    TEXT NOT NULL DEFAULT '0,1,2,3,4'   -- Monday = 0
);

CREATE TABLE IF NOT EXISTS appointments (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id       INTEGER NOT NULL REFERENCES users (id),
    doctor_id        INTEGER NOT NULL REFERENCES doctors (id),
    start_at         DATETIME NOT NULL,
    end_at           DATETIME NOT NULL,
    reason           TEXT,
    status           TEXT NOT NULL DEFAULT 'scheduled'
                     CHECK (status IN ('scheduled', 'checked_in', 'in_progress',
                                       'completed', 'cancelled', 'no_show')),
    paid_amount      REAL NOT NULL DEFAULT 0,
    reschedule_count INTEGER NOT NULL DEFAULT 0,
    reminder_sent    INTEGER NOT NULL DEFAULT 0,
    created_at       DATETIME NOT NULL,
    checked_in_at    DATETIME,
    started_at       DATETIME,
    finished_at      DATETIME,
    cancelled_at     DATETIME
);
CREATE INDEX IF NOT EXISTS ix_appointments_doctor ON appointments (doctor_id, start_at);
CREATE INDEX IF NOT EXISTS ix_appointments_patient ON appointments (patient_id, start_at);
CREATE INDEX IF NOT EXISTS ix_appointments_status ON appointments (status, start_at);

CREATE TABLE IF NOT EXISTS prescriptions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    appointment_id INTEGER NOT NULL UNIQUE REFERENCES appointments (id),
    diagnosis      TEXT NOT NULL,
    medications    TEXT,
    instructions   TEXT,
    studies        TEXT,
    follow_up      TEXT,
    created_at     DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS surveys (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    appointment_id INTEGER NOT NULL REFERENCES appointments (id),
    rater_role     TEXT NOT NULL CHECK (rater_role IN ('patient', 'doctor')),
    rating         INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment        TEXT,
    created_at     DATETIME NOT NULL,
    UNIQUE (appointment_id, rater_role)
);

CREATE TABLE IF NOT EXISTS payments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    appointment_id INTEGER NOT NULL REFERENCES appointments (id),
    patient_id     INTEGER NOT NULL REFERENCES users (id),
    kind           TEXT NOT NULL CHECK (kind IN ('consult', 'refund', 'late_change_fee')),
    amount         REAL NOT NULL,          -- negative for refunds
    reference      TEXT NOT NULL,
    note           TEXT,
    created_at     DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users (id),
    appointment_id INTEGER REFERENCES appointments (id),
    kind           TEXT NOT NULL,
    message        TEXT NOT NULL,
    created_at     DATETIME NOT NULL,
    is_read        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_notifications_user ON notifications (user_id, id);
