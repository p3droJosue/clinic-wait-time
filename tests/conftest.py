"""Test setup: a fresh database per test, a clock the test controls, and a few people."""
import html as htmllib
import re
from urllib.parse import unquote
from datetime import datetime, timedelta

import pytest
from werkzeug.security import generate_password_hash

from clinic import create_app
from clinic.db import get_db, transaction

PASSWORD = "test-pass-123"
PASSWORD_HASH = generate_password_hash(PASSWORD)   # hashed once; hashing is deliberately slow
MONDAY_8AM = datetime(2027, 1, 4, 8, 0)
assert MONDAY_8AM.weekday() == 0


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now

    def set(self, now):
        self.now = now

    def advance(self, **delta):
        self.now += timedelta(**delta)


@pytest.fixture
def clock():
    return Clock(MONDAY_8AM)


def _seed_people(db, now):
    ids = {}
    with transaction(db):
        def user(key, name, role):
            ids[key] = db.execute(
                "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?,?,?,?,?)",
                (name, f"{key}@test.example", PASSWORD_HASH, role, now)).lastrowid

        user("ana", "Ana Patient", "patient")
        user("ben", "Ben Patient", "patient")
        user("desk", "Desk Staff", "frontdesk")
        user("cardio_user", "Dr. Carla Cardio", "doctor")
        user("trauma_user", "Dr. Tom Trauma", "doctor")
        ids["cardio"] = db.execute(
            "INSERT INTO doctors (user_id, specialty, room, fee, slot_minutes, work_start, work_end, work_days)"
            " VALUES (?, 'Cardiology', 'Room 1', 80, 30, '09:00', '17:00', '0,1,2,3,4')",
            (ids["cardio_user"],)).lastrowid
        ids["trauma"] = db.execute(
            "INSERT INTO doctors (user_id, specialty, room, fee, slot_minutes, work_start, work_end, work_days)"
            " VALUES (?, 'Traumatology', 'Room 2', 60, 20, '09:00', '13:00', '0,1,2,3,4')",
            (ids["trauma_user"],)).lastrowid
    return ids


@pytest.fixture
def app(tmp_path, clock):
    app = create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "test.sqlite3"),
        "SECRET_KEY": "test-secret",
        "NOW_FUNC": clock,
        "AUTO_SEED": False,
    })
    with app.app_context():
        app.config["IDS"] = _seed_people(get_db(), clock())
    return app


@pytest.fixture
def ids(app):
    return app.config["IDS"]


@pytest.fixture
def db(app):
    with app.app_context():
        yield get_db()


class Browser:
    """A logged-in user clicking through the app. Counts requests to measure effort."""

    def __init__(self, client):
        self.client = client
        self.requests = 0

    def _token(self):
        with self.client.session_transaction() as session:
            session.setdefault("csrf_token", "test-csrf-token")
            return session["csrf_token"]

    def get(self, url, **kw):
        self.requests += 1
        return self.client.get(url, **kw)

    def post(self, url, data=None, **kw):
        self.requests += 1
        data = dict(data or {})
        data.setdefault("csrf_token", self._token())
        return self.client.post(url, data=data, **kw)

    def login(self, key):
        response = self.post("/login", {"email": f"{key}@test.example", "password": PASSWORD})
        assert response.status_code == 302, "login failed"
        return self


@pytest.fixture
def browser(app):
    def make(key=None):
        b = Browser(app.test_client())
        return b.login(key) if key else b
    return make


def text_of(response):
    """Page text without tags or extra whitespace, for readable assertions."""
    html = response.get_data(as_text=True)
    html = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S)
    return htmllib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip())


def links_of(response):
    """Page HTML with URL-encoding undone, so links can be matched as plain text."""
    return unquote(htmllib.unescape(response.get_data(as_text=True)))
