"""
database.py — DB init, schema, and all query functions for BarBoard
SQLite, accessed via sqlite3 standard library.
"""

import sqlite3
import os
import sys
import hashlib
import hmac
import secrets
from collections import defaultdict
from datetime import datetime, date, timedelta
import calendar
import json
import logging

#
# //Connection helper//
#

def get_data_dir() -> str:
    """
    The one folder that holds barboard.db, .secret_key and barboard.log.
    app.py uses this too, so the three files can never end up in different places.

    Priority:
      1. BARBOARD_DB   — exact DB file; the key and log go in the same folder (opt-in, never set by an installer)
      2. Installed exe (Uninstall.exe sits next to it) — %APPDATA%\\BarBoard, however it was launched
      3. Portable exe  — the exe's folder (never sys._MEIPASS, which is a temp dir)
      4. Dev run       — the project folder
    """
    env_db = os.environ.get("BARBOARD_DB", "").strip()
    if env_db:
        return os.path.dirname(os.path.abspath(env_db))
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        appdata = os.environ.get("APPDATA", "").strip()
        # //The installer puts Uninstall.exe beside the exe; Program Files is not writable for normal users//
        if appdata and os.path.exists(os.path.join(exe_dir, "Uninstall.exe")):
            path = os.path.join(appdata, "BarBoard")
            os.makedirs(path, exist_ok=True)
            return path
        return exe_dir
    return os.path.dirname(os.path.abspath(__file__))


def _get_db_path() -> str:
    env_db = os.environ.get("BARBOARD_DB", "").strip()
    if env_db:
        return env_db
    return os.path.join(get_data_dir(), "barboard.db")

DB_PATH = _get_db_path()


def stray_db_warning():
    """
    Frozen exe only: a barboard.db next to the exe that is NOT the one in use. Returns a message or None.
    Data is never merged or moved automatically; this just stops it from being a silent second database.
    """
    if not getattr(sys, "frozen", False):
        return None
    stray = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "barboard.db")
    if os.path.exists(stray) and os.path.abspath(stray) != os.path.abspath(DB_PATH):
        return f"Another database exists at {stray} and is NOT in use. BarBoard is using {DB_PATH}"
    return None


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


#
# //Password helpers//
#

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000)
    return f"{salt}:{dk.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        salt, dk_hex = stored.split(":", 1)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000)
        return hmac.compare_digest(dk.hex(), dk_hex)
    except Exception:
        return False


#
# //Schema creation//
#

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    username     TEXT NOT NULL UNIQUE,
    password     TEXT NOT NULL,
    full_name    TEXT NOT NULL,
    role         TEXT NOT NULL DEFAULT 'staff',   -- admin | manager | staff
    email        TEXT,
    phone        TEXT,
    pin          TEXT,                             -- optional 4-digit clock-in PIN
    hourly_rate  REAL NOT NULL DEFAULT 0,          -- optional, used in payroll CSV
    active       INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS certifications (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    cert    TEXT NOT NULL   -- e.g. Bartender, Barback, MOD, Server, Security
);

CREATE TABLE IF NOT EXISTS availability (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day_of_week     INTEGER NOT NULL,  -- 0=Mon … 6=Sun
    available       INTEGER NOT NULL DEFAULT 1,  -- 1=available, 0=unavailable
    preferred_start TEXT,
    preferred_end   TEXT,
    note            TEXT,
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS shifts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,
    week_start  TEXT NOT NULL,   -- ISO date of Monday for that week
    day_date    TEXT NOT NULL,   -- ISO date of the actual shift day
    start_time  TEXT NOT NULL,   -- HH:MM
    end_time    TEXT NOT NULL,   -- HH:MM
    role_label  TEXT,            -- e.g. Bartender, Barback, MOD
    notes       TEXT,
    created_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    original_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL  -- who had it before approved time off freed it
);

CREATE TABLE IF NOT EXISTS templates (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT,
    created_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS template_slots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    template_id     INTEGER NOT NULL REFERENCES templates(id) ON DELETE CASCADE,
    day_of_week     INTEGER NOT NULL,  -- 0=Mon … 6=Sun
    start_time      TEXT NOT NULL,
    end_time        TEXT NOT NULL,
    role_label      TEXT,              -- e.g. Bartender, Barback, MOD
    user_id         INTEGER REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS time_records (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    clock_in    TEXT NOT NULL,
    clock_out   TEXT,
    break_mins  INTEGER NOT NULL DEFAULT 0,
    notes       TEXT,
    edited_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    edited_at   TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS swap_requests (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    requester_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    shift_id        INTEGER NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
    target_shift_id INTEGER REFERENCES shifts(id) ON DELETE SET NULL,
    status          TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | rejected
    reason          TEXT,
    reviewed_by     INTEGER REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at     TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tip_records (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tip_date    TEXT NOT NULL,
    total_tips  REAL NOT NULL,
    created_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tip_distributions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tip_id      INTEGER NOT NULL REFERENCES tip_records(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    hours       REAL NOT NULL,
    share       REAL NOT NULL,
    role_snapshot TEXT             -- role of the employee at time of distribution
);

CREATE TABLE IF NOT EXISTS tip_audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tip_id      INTEGER NOT NULL,  -- kept even after tip_record is deleted
    action      TEXT NOT NULL,     -- 'created' | 'edited' | 'deleted'
    actor_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    actor_name  TEXT,              -- denormalised so it survives user deletion
    note        TEXT,              -- optional manager note attached to the action
    snapshot    TEXT,              -- JSON of the tip_record + distributions at that moment
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    actor_id     INTEGER,                -- no FK on purpose: the entry must outlive the user
    actor_name   TEXT NOT NULL,          -- name at the time ("System" for automatic / command-line actions)
    action       TEXT NOT NULL,          -- 'category.verb', e.g. 'time_record.edit'
    target_type  TEXT,
    target_id    INTEGER,
    target_label TEXT,                   -- readable name of what was changed (kept even if it is deleted later)
    summary      TEXT NOT NULL,          -- one human-readable line
    details      TEXT                    -- JSON: {"changes": {field: [old, new]}} or a snapshot
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_action  ON audit_log(action);
CREATE INDEX IF NOT EXISTS idx_audit_actor   ON audit_log(actor_id);
-- // Append-only: the app (or a bug in it) can never edit or remove an entry //
CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;

CREATE TABLE IF NOT EXISTS shift_fair_tracking (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    shift_id    INTEGER NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
    is_friday_night  INTEGER NOT NULL DEFAULT 0,
    is_closing       INTEGER NOT NULL DEFAULT 0,
    is_weekend       INTEGER NOT NULL DEFAULT 0
);

-- // Staff asking to pick up an unassigned ("open") shift; a manager approves one claim //
CREATE TABLE IF NOT EXISTS shift_claims (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    shift_id    INTEGER NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | rejected | withdrawn | closed
    reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_shift_claims_pending ON shift_claims(shift_id, user_id) WHERE status='pending';

CREATE TABLE IF NOT EXISTS notifications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    message     TEXT NOT NULL,
    link        TEXT,
    read        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS writeup_settings (
    id                    INTEGER PRIMARY KEY DEFAULT 1,
    suspension_threshold  INTEGER NOT NULL DEFAULT 3,   -- writeups before auto-suspend
    suspension_enabled    INTEGER NOT NULL DEFAULT 1,
    noshow_buffer_minutes INTEGER NOT NULL DEFAULT 10,  -- minutes after shift START before auto no-show writeup
    lateness_minutes      INTEGER NOT NULL DEFAULT 15   -- auto-writeup threshold for late clock-ins (0 = disabled)
);

-- // Overtime rules used by the dashboard, payroll CSV, hours summary and time clock pages //
CREATE TABLE IF NOT EXISTS payroll_settings (
    id              INTEGER PRIMARY KEY DEFAULT 1,
    weekly_ot_hours REAL NOT NULL DEFAULT 40,    -- overtime after this many hours per Mon-Sun week (0 = no weekly overtime)
    daily_ot_hours  REAL NOT NULL DEFAULT 0,     -- overtime after this many hours in one day (0 = off)
    ot_multiplier   REAL NOT NULL DEFAULT 1.5,   -- pay multiplier for overtime hours
    locked_through  TEXT                         -- payroll lock: time records starting on/before this day (YYYY-MM-DD) are frozen
);

CREATE TABLE IF NOT EXISTS writeups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    issued_by   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    notes       TEXT,
    -- lateness context (populated for auto-issued late/no-show writeups)
    late_minutes  INTEGER,
    shift_date    TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    -- draft = auto-detected, awaiting manager review (invisible to staff, never counted)
    -- issued = confirmed/manual, dismissed = rejected by a manager (kept so detection does not re-create it)
    status      TEXT NOT NULL DEFAULT 'issued',
    reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS trusted_devices (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    label        TEXT    NOT NULL,
    token_hash   TEXT    NOT NULL UNIQUE,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now')),
    last_used_at TEXT,
    created_by   INTEGER REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS leave_requests (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    request_type TEXT    NOT NULL,
    date_from    TEXT    NOT NULL,
    date_to      TEXT    NOT NULL,
    reason       TEXT,
    status       TEXT    NOT NULL DEFAULT 'pending',
    reviewed_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at  TEXT,
    admin_notes  TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);
"""


def init_db():
    with get_conn() as conn:
        conn.executescript(SCHEMA)
        # //Seed writeup settings row if missing//
        conn.execute(
            "INSERT OR IGNORE INTO writeup_settings (id, suspension_threshold, suspension_enabled, noshow_buffer_minutes, lateness_minutes) VALUES (1, 3, 1, 10, 15)"
        )
        # //Seed payroll/overtime rules (40 h/week, no daily limit, 1.5x) if missing//
        conn.execute("INSERT OR IGNORE INTO payroll_settings (id) VALUES (1)")
        # //Live migrations for columns added after initial release//
        _pay_cols = {r["name"] for r in conn.execute("PRAGMA table_info(payroll_settings)").fetchall()}
        if "locked_through" not in _pay_cols:
            conn.execute("ALTER TABLE payroll_settings ADD COLUMN locked_through TEXT")
        _user_cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "hourly_rate" not in _user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN hourly_rate REAL NOT NULL DEFAULT 0")
        _ws_cols = {r["name"] for r in conn.execute("PRAGMA table_info(writeup_settings)").fetchall()}
        if "noshow_buffer_minutes" not in _ws_cols:
            # //migrate old column name if present//
            if "grace_minutes" in _ws_cols:
                conn.execute("ALTER TABLE writeup_settings RENAME COLUMN grace_minutes TO noshow_buffer_minutes")
            else:
                conn.execute("ALTER TABLE writeup_settings ADD COLUMN noshow_buffer_minutes INTEGER NOT NULL DEFAULT 10")
        if "lateness_minutes" not in _ws_cols:
            conn.execute("ALTER TABLE writeup_settings ADD COLUMN lateness_minutes INTEGER NOT NULL DEFAULT 15")
        # //Drop dead rule_id column from writeups (SQLite >= 3.35)//
        _wu_cols = {r["name"] for r in conn.execute("PRAGMA table_info(writeups)").fetchall()}
        # //Draft/confirm workflow: existing writeups were already in effect, so they migrate as 'issued'//
        if "status" not in _wu_cols:
            conn.execute("ALTER TABLE writeups ADD COLUMN status TEXT NOT NULL DEFAULT 'issued'")
        if "reviewed_by" not in _wu_cols:
            conn.execute("ALTER TABLE writeups ADD COLUMN reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL")
        if "reviewed_at" not in _wu_cols:
            conn.execute("ALTER TABLE writeups ADD COLUMN reviewed_at TEXT")
        # //Approved time off frees upcoming shifts; remember who had them//
        _shift_cols = {r["name"] for r in conn.execute("PRAGMA table_info(shifts)").fetchall()}
        if "original_user_id" not in _shift_cols:
            conn.execute("ALTER TABLE shifts ADD COLUMN original_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL")
        if "rule_id" in _wu_cols:
            try:
                conn.execute("ALTER TABLE writeups DROP COLUMN rule_id")
            except Exception:
                pass  # SQLite < 3.35 — column stays but is never written/read
        # //Drop dead columns from template_slots (SQLite >= 3.35)//
        _ts_cols = {r["name"] for r in conn.execute("PRAGMA table_info(template_slots)").fetchall()}
        for _dead_col in ("required_cert",):
            if _dead_col in _ts_cols:
                try:
                    conn.execute(f"ALTER TABLE template_slots DROP COLUMN {_dead_col}")
                except Exception:
                    pass  # SQLite < 3.35 — column stays but is never written/read
        # //Restore role_label if it was previously dropped//
        if "role_label" not in _ts_cols:
            conn.execute("ALTER TABLE template_slots ADD COLUMN role_label TEXT")
        # //Add two-stage swap approval column//
        _sr_cols = {r["name"] for r in conn.execute("PRAGMA table_info(swap_requests)").fetchall()}
        if "target_status" not in _sr_cols:
            conn.execute("ALTER TABLE swap_requests ADD COLUMN target_status TEXT")
        # //Add login-lockout columns to users//
        _u_cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "failed_attempts" not in _u_cols:
            conn.execute("ALTER TABLE users ADD COLUMN failed_attempts INTEGER DEFAULT 0")
        if "locked_until" not in _u_cols:
            conn.execute("ALTER TABLE users ADD COLUMN locked_until TEXT")
        # //Add shift_id to time_records for precise clock-in matching//
        _tr_cols = {r["name"] for r in conn.execute("PRAGMA table_info(time_records)").fetchall()}
        if "shift_id" not in _tr_cols:
            conn.execute("ALTER TABLE time_records ADD COLUMN shift_id INTEGER REFERENCES shifts(id) ON DELETE SET NULL")
        # //Add role_snapshot to tip_distributions (audit trail)//
        _td_cols = {r["name"] for r in conn.execute("PRAGMA table_info(tip_distributions)").fetchall()}
        if "role_snapshot" not in _td_cols:
            conn.execute("ALTER TABLE tip_distributions ADD COLUMN role_snapshot TEXT")
        # //Add note field to tip_records//
        _tip_cols = {r["name"] for r in conn.execute("PRAGMA table_info(tip_records)").fetchall()}
        if "note" not in _tip_cols:
            conn.execute("ALTER TABLE tip_records ADD COLUMN note TEXT")
        conn.commit()


#
# //User queries//
#

def get_user_by_username(username: str):
    with get_conn() as conn:
        return conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()


def get_user_by_id(user_id: int):
    with get_conn() as conn:
        return conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()


def get_all_users(active_only=True):
    with get_conn() as conn:
        if active_only:
            return conn.execute(
                "SELECT * FROM users WHERE active=1 ORDER BY full_name"
            ).fetchall()
        return conn.execute("SELECT * FROM users ORDER BY full_name").fetchall()


def count_admins():
    """Return the number of active admin accounts."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role='admin' AND active=1"
        ).fetchone()
        return row[0] if row else 0


def has_users() -> bool:
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def create_first_admin(username, password, full_name):
    """
    First-run setup: create the owner account, but only if the users table is still empty.
    The check and the insert are one statement, so two simultaneous setups cannot both win.
    Returns the new user id, or None if an account already exists.
    """
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO users (username, password, full_name, role) "
            "SELECT ?,?,?,'admin' WHERE NOT EXISTS (SELECT 1 FROM users)",
            (username, hash_password(password), full_name),
        )
        conn.commit()
        return cur.lastrowid if cur.rowcount == 1 else None


def create_user(username, password, full_name, role, email="", phone="", pin="", hourly_rate=0.0):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO users (username,password,full_name,role,email,phone,pin,hourly_rate) VALUES (?,?,?,?,?,?,?,?)",
            (username, hash_password(password), full_name, role, email, phone, pin, hourly_rate or 0.0),
        )
        conn.commit()


# //Last-admin guard lives here (one atomic statement) so two admins acting at once can't leave zero//
_NOT_LAST_ADMIN = """NOT (role='admin' AND active=1
                 AND (SELECT COUNT(*) FROM users WHERE role='admin' AND active=1) <= 1)"""


def update_user(user_id, full_name, role, email, phone, pin, active, hourly_rate=0.0):
    """Returns False (and changes nothing) if this would demote/deactivate the only active admin."""
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE users SET full_name=?,role=?,email=?,phone=?,pin=?,active=?,hourly_rate=? WHERE id=? AND "
            "(? = 'admin' AND ? = 1 OR " + _NOT_LAST_ADMIN + ")",
            (full_name, role, email, phone, pin, active, hourly_rate or 0.0, user_id, role, active),
        )
        conn.commit()
        return cur.rowcount == 1


def update_user_password(user_id, new_password):
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET password=? WHERE id=?",
            (hash_password(new_password), user_id),
        )
        conn.commit()


def deactivate_user(user_id):
    """Soft-delete: sets active=0. Preserves all history (shifts, writeups, etc.)."""
    with get_conn() as conn:
        cur = conn.execute("UPDATE users SET active=0 WHERE id=? AND " + _NOT_LAST_ADMIN, (user_id,))
        conn.commit()
        return cur.rowcount == 1


def delete_user(user_id):
    """Hard-delete. Use only when a permanent purge is explicitly needed."""
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM users WHERE id=? AND " + _NOT_LAST_ADMIN +
            # //time records cascade-delete with the user: never wipe a paid/locked period//
            f" AND NOT EXISTS (SELECT 1 FROM time_records t WHERE t.user_id=users.id AND date(t.clock_in) <= {_LOCK_SQL})",
            (user_id,))
        conn.commit()
        return cur.rowcount == 1


#
# //Certifications//
#

def get_user_certs(user_id):
    with get_conn() as conn:
        return [
            r["cert"]
            for r in conn.execute(
                "SELECT cert FROM certifications WHERE user_id=?", (user_id,)
            ).fetchall()
        ]


def set_user_certs(user_id, certs: list):
    with get_conn() as conn:
        conn.execute("DELETE FROM certifications WHERE user_id=?", (user_id,))
        for cert in certs:
            if cert.strip():
                conn.execute(
                    "INSERT INTO certifications (user_id, cert) VALUES (?,?)",
                    (user_id, cert.strip()),
                )
        conn.commit()


def get_all_certs_map():
    """Returns {user_id: [cert, ...]}"""
    with get_conn() as conn:
        rows = conn.execute("SELECT user_id, cert FROM certifications").fetchall()
    result = {}
    for r in rows:
        result.setdefault(r["user_id"], []).append(r["cert"])
    return result


#
# //Availability//
#

def get_user_availability(user_id):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM availability WHERE user_id=? ORDER BY day_of_week",
            (user_id,),
        ).fetchall()


def upsert_availability(user_id, day_of_week, available, preferred_start, preferred_end, note):
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id FROM availability WHERE user_id=? AND day_of_week=?",
            (user_id, day_of_week),
        ).fetchone()
        now = datetime.utcnow().isoformat()
        if existing:
            conn.execute(
                "UPDATE availability SET available=?,preferred_start=?,preferred_end=?,note=?,updated_at=? WHERE id=?",
                (available, preferred_start, preferred_end, note, now, existing["id"]),
            )
        else:
            conn.execute(
                "INSERT INTO availability (user_id,day_of_week,available,preferred_start,preferred_end,note,updated_at) VALUES (?,?,?,?,?,?,?)",
                (user_id, day_of_week, available, preferred_start, preferred_end, note, now),
            )
        conn.commit()


def get_availability_map():
    """Returns {user_id: {day_of_week: row}} for all staff. Availability is
    set per day-of-week (not per specific date), so this is not month/week scoped."""
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM availability").fetchall()
    result = {}
    for r in rows:
        result.setdefault(r["user_id"], {})[r["day_of_week"]] = dict(r)
    return result


#
# //Shifts//
#

def get_week_start(for_date: date) -> date:
    """Return the Monday of the week containing for_date."""
    return for_date - timedelta(days=for_date.weekday())


def get_shifts_for_week(week_start: str):
    with get_conn() as conn:
        return conn.execute(
            """SELECT s.*, u.full_name, u.role as user_role
               FROM shifts s
               LEFT JOIN users u ON u.id = s.user_id
               WHERE s.week_start=?
               ORDER BY s.day_date, s.start_time""",
            (week_start,),
        ).fetchall()


def get_shifts_for_month(year: int, month: int):
    """Return all shifts for the given calendar month."""
    first = date(year, month, 1).isoformat()
    last  = date(year, month, calendar.monthrange(year, month)[1]).isoformat()
    with get_conn() as conn:
        return conn.execute(
            """SELECT s.*, u.full_name, u.role as user_role
               FROM shifts s
               LEFT JOIN users u ON u.id = s.user_id
               WHERE s.day_date >= ? AND s.day_date <= ?
               ORDER BY s.day_date, s.start_time""",
            (first, last),
        ).fetchall()


def get_shifts_for_user_week(user_id, week_start):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM shifts WHERE user_id=? AND week_start=? ORDER BY day_date, start_time",
            (user_id, week_start),
        ).fetchall()


def get_shift_by_id(shift_id):
    with get_conn() as conn:
        return conn.execute(
            """SELECT s.*, u.full_name FROM shifts s
               LEFT JOIN users u ON u.id=s.user_id
               WHERE s.id=?""",
            (shift_id,),
        ).fetchone()


def create_shift(user_id, week_start, day_date, start_time, end_time, role_label, notes, created_by):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO shifts (user_id,week_start,day_date,start_time,end_time,role_label,notes,created_by) VALUES (?,?,?,?,?,?,?,?)",
            (user_id, week_start, day_date, start_time, end_time, role_label, notes, created_by),
        )
        conn.commit()
        shift_id = cur.lastrowid

    # //Fair-shift tracking//
    _update_fair_tracking(shift_id, day_date, end_time)
    return shift_id


def update_shift(shift_id, user_id, day_date, start_time, end_time, role_label, notes):
    week_start = get_week_start(date.fromisoformat(day_date)).isoformat()
    with get_conn() as conn:
        conn.execute(
            "UPDATE shifts SET user_id=?,week_start=?,day_date=?,start_time=?,end_time=?,role_label=?,notes=? WHERE id=?",
            (user_id, week_start, day_date, start_time, end_time, role_label, notes, shift_id),
        )
        conn.execute("DELETE FROM shift_fair_tracking WHERE shift_id=?", (shift_id,))
        conn.commit()
    _update_fair_tracking(shift_id, day_date, end_time)
    if user_id:                      # a manager assigned it directly: settle any pending claims
        _resolve_claims_after_assignment(shift_id, user_id)


def delete_shift(shift_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM shifts WHERE id=?", (shift_id,))
        conn.commit()


def _update_fair_tracking(shift_id, day_date, end_time):
    d = date.fromisoformat(day_date)
    weekday = d.weekday()  # 0=Mon 6=Sun
    is_friday_night = 1 if weekday == 4 else 0
    is_weekend = 1 if weekday >= 5 else 0
    try:
        end_hour = int(end_time.split(":")[0])
    except Exception:
        end_hour = 0
    is_closing = 1 if end_hour >= 22 or end_hour == 0 else 0

    row = get_shift_by_id(shift_id)
    if not row or not row["user_id"]:
        return
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO shift_fair_tracking (user_id,shift_id,is_friday_night,is_closing,is_weekend) VALUES (?,?,?,?,?)",
            (row["user_id"], shift_id, is_friday_night, is_closing, is_weekend),
        )
        conn.commit()


def check_shift_overlap(user_id, day_date, start_time, end_time, exclude_id=None):
    """Return True if there's an overlapping shift for this user on this day."""
    with get_conn() as conn:
        q = """SELECT id FROM shifts
               WHERE user_id=? AND day_date=? AND id!=?
               AND start_time < ? AND end_time > ?"""
        exclude = exclude_id or -1
        row = conn.execute(q, (user_id, day_date, exclude, end_time, start_time)).fetchone()
    return row is not None


def get_weekly_hours(user_id, week_start):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT start_time, end_time FROM shifts WHERE user_id=? AND week_start=?",
            (user_id, week_start),
        ).fetchall()
    total = 0.0
    for r in rows:
        try:
            sh, sm = map(int, r["start_time"].split(":"))
            eh, em = map(int, r["end_time"].split(":"))
            diff = (eh * 60 + em) - (sh * 60 + sm)
            if diff < 0:
                diff += 1440
            total += diff / 60
        except Exception:
            pass
    return total


def get_overtime_flags(week_start):
    """Return list of dicts for users whose *scheduled* hours exceed the weekly overtime threshold."""
    limit = get_payroll_rules()["weekly_ot_hours"]
    if limit <= 0:                       # no weekly overtime rule -> nothing to warn about
        return []
    with get_conn() as conn:
        users = conn.execute(
            """SELECT DISTINCT u.id, u.full_name
               FROM shifts s JOIN users u ON u.id = s.user_id
               WHERE s.week_start = ? AND u.active = 1""",
            (week_start,),
        ).fetchall()
    flags = []
    for u in users:
        h = get_weekly_hours(u["id"], week_start)
        if h > limit:
            flags.append({
                "user_id": u["id"],
                "full_name": u["full_name"],
                "scheduled_hours": round(h, 1),
                "overtime_hours": round(h - limit, 1),
            })
    return flags


def check_role_coverage(week_start):
    """Return list of (day_date, issue_string) for days missing a required role.

    Checks shifts.role_label — the actual role someone is working that night.
    Opener and Closer are bartender sub-roles and satisfy the Bartender coverage
    requirement (an opener or closer is always a bartender working that shift type).
    """
    # //Role labels that count as having a Bartender on for coverage purposes//
    BARTENDER_EQUIV = {"Bartender", "Opener", "Closer"}

    with get_conn() as conn:
        rows = conn.execute(
            "SELECT day_date, role_label FROM shifts WHERE week_start = ?",
            (week_start,),
        ).fetchall()

    roles_by_day = {}
    for r in rows:
        roles_by_day.setdefault(r["day_date"], set())
        if r["role_label"]:
            roles_by_day[r["day_date"]].add(r["role_label"])

    issues = []
    for day, roles in sorted(roles_by_day.items()):
        if not roles.intersection(BARTENDER_EQUIV):
            issues.append((day, "No Bartender assigned"))
        if "Manager on Duty" not in roles:
            issues.append((day, "No Manager on Duty (MOD) assigned"))
    return issues


def get_fair_schedule_stats():
    """Returns {user_id: {full_name, total_shifts, friday_nights, closing, weekend}}"""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT u.id, u.full_name,
                      COUNT(ft.id)            as total_shifts,
                      SUM(ft.is_friday_night) as friday_nights,
                      SUM(ft.is_closing)      as closing,
                      SUM(ft.is_weekend)      as weekend
               FROM shift_fair_tracking ft
               JOIN users u ON u.id=ft.user_id
               GROUP BY u.id, u.full_name""",
        ).fetchall()
    return {r["id"]: dict(r) for r in rows}


def get_upcoming_shifts(user_id, limit=5):
    """
    Next N shifts for a user that haven't finished yet.
    Overnight shifts (end_time < start_time, e.g. 22:00–02:00) are never
    excluded on their start day — only standard shifts whose end_time has passed.
    """
    today    = date.today().isoformat()
    now_time = datetime.now().strftime("%H:%M")
    with get_conn() as conn:
        return conn.execute(
            """SELECT s.*, u.full_name
               FROM shifts s
               LEFT JOIN users u ON u.id = s.user_id
               WHERE s.user_id = ?
                 AND s.day_date >= ?
                 AND NOT (
                       s.day_date = ?
                       AND s.end_time > s.start_time
                       AND s.end_time <= ?
                 )
               ORDER BY s.day_date, s.start_time
               LIMIT ?""",
            (user_id, today, today, now_time, limit),
        ).fetchall()


#
# //Templates//
#

def get_all_templates():
    with get_conn() as conn:
        return conn.execute(
            """SELECT t.*, u.full_name as creator,
                      (SELECT COUNT(*) FROM template_slots ts WHERE ts.template_id = t.id) as slot_count
               FROM templates t
               LEFT JOIN users u ON u.id=t.created_by
               ORDER BY t.created_at DESC"""
        ).fetchall()


def get_template_by_id(template_id):
    with get_conn() as conn:
        return conn.execute("SELECT * FROM templates WHERE id=?", (template_id,)).fetchone()


def get_template_slots(template_id):
    with get_conn() as conn:
        # //Migrate: add user_id column if missing (for existing databases)//
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(template_slots)").fetchall()]
        if "user_id" not in cols:
            conn.execute("ALTER TABLE template_slots ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE SET NULL")
            conn.commit()
        return conn.execute(
            """SELECT ts.*, u.full_name as assigned_name
               FROM template_slots ts
               LEFT JOIN users u ON u.id = ts.user_id
               WHERE ts.template_id=? ORDER BY ts.day_of_week, ts.start_time""",
            (template_id,),
        ).fetchall()


def create_template(name, description, created_by):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO templates (name,description,created_by) VALUES (?,?,?)",
            (name, description, created_by),
        )
        conn.commit()
        return cur.lastrowid


def delete_template(template_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM templates WHERE id=?", (template_id,))
        conn.commit()


def add_template_slot(template_id, day_of_week, start_time, end_time, user_id=None, role_label=""):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO template_slots (template_id,day_of_week,start_time,end_time,role_label,user_id) VALUES (?,?,?,?,?,?)",
            (template_id, day_of_week, start_time, end_time, role_label or "", user_id or None),
        )
        conn.commit()


def delete_template_slot(slot_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM template_slots WHERE id=?", (slot_id,))
        conn.commit()


def apply_template_to_month(template_id, year, month, created_by, skip_existing=True):
    """
    Generate shifts from a template for every occurrence of each slot's
    day-of-week within the given calendar month.

    If skip_existing is True, a slot is skipped for a date where a shift
    with the same user/time already exists — avoids duplicates on re-apply.

    Returns (created_ids, skipped_count).
    """

    slots = get_template_slots(template_id)
    if not slots:
        return [], 0

    days_in_month = calendar.monthrange(year, month)[1]
    created = []
    skipped = 0

    for slot in slots:
        target_dow = slot["day_of_week"]  # 0=Mon .. 6=Sun
        for day_num in range(1, days_in_month + 1):
            d = date(year, month, day_num)
            if d.weekday() != target_dow:
                continue

            day_date = d.isoformat()
            week_start_str = get_week_start(d).isoformat()

            if skip_existing:
                with get_conn() as conn:
                    dup = conn.execute(
                        """SELECT id FROM shifts
                           WHERE day_date=? AND start_time=? AND end_time=?
                           AND (user_id=? OR (user_id IS NULL AND ? IS NULL))""",
                        (day_date, slot["start_time"], slot["end_time"],
                         slot["user_id"], slot["user_id"]),
                    ).fetchone()
                if dup:
                    skipped += 1
                    continue

            sid = create_shift(
                user_id=slot["user_id"],
                week_start=week_start_str,
                day_date=day_date,
                start_time=slot["start_time"],
                end_time=slot["end_time"],
                role_label=slot["role_label"] or "",
                notes="",
                created_by=created_by,
            )
            created.append(sid)

    return created, skipped


#
# //Time Records//
#

def get_open_record(user_id):
    """Return an open (no clock_out) time record for this user, if any."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM time_records WHERE user_id=? AND clock_out IS NULL ORDER BY clock_in DESC LIMIT 1",
            (user_id,),
        ).fetchone()


def get_clocked_in_user_ids():
    """Return a set of user IDs that currently have an open time record.

    Used by any view that needs to show clocked-in status for multiple staff
    at once, avoiding an N+1 query (one per staff member).
    """
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT user_id FROM time_records WHERE clock_out IS NULL"
        ).fetchall()
    return {row["user_id"] for row in rows}


def clock_in(user_id):
    now = datetime.now()
    now_str = now.isoformat(timespec="seconds")
    today = now.date().isoformat()

    # //Find the best-matching shift for this clock-in (within ±1 h of shift start)//
    matched_shift_id = None
    with get_conn() as conn:
        shifts_today = conn.execute(
            "SELECT id, start_time FROM shifts WHERE user_id=? AND day_date=? ORDER BY start_time",
            (user_id, today),
        ).fetchall()
    if shifts_today:
        best, best_delta = None, None
        for s in shifts_today:
            try:
                sh, sm = map(int, s["start_time"].split(":"))
                shift_dt = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
                delta = abs((now - shift_dt).total_seconds())
                if delta <= 3600 and (best_delta is None or delta < best_delta):
                    best, best_delta = s, delta
            except Exception:
                continue
        if best:
            matched_shift_id = best["id"]

    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO time_records (user_id, clock_in, shift_id) VALUES (?,?,?)",
            (user_id, now_str, matched_shift_id),
        )
        conn.commit()
        return cur.lastrowid


def clock_out(record_id, break_mins=0, notes=""):
    now = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        conn.execute(
            "UPDATE time_records SET clock_out=?, break_mins=?, notes=? WHERE id=?",
            (now, break_mins, notes, record_id),
        )
        conn.commit()


def get_time_records(user_id=None, start_date=None, end_date=None):
    with get_conn() as conn:
        q = """SELECT tr.*, u.full_name, u.username,
                      e.full_name as editor_name
               FROM time_records tr
               JOIN users u ON u.id=tr.user_id
               LEFT JOIN users e ON e.id=tr.edited_by
               WHERE 1=1"""
        params = []
        if user_id:
            q += " AND tr.user_id=?"
            params.append(user_id)
        if start_date:
            q += " AND date(tr.clock_in)>=?"
            params.append(start_date)
        if end_date:
            q += " AND date(tr.clock_in)<=?"
            params.append(end_date)
        q += " ORDER BY tr.clock_in DESC"
        return conn.execute(q, params).fetchall()


def edit_time_record(record_id, clock_in, clock_out, break_mins, notes, edited_by):
    """Returns False (nothing changed) if the record, or the date it would move to, is in a
    locked pay period, or the new start time is not a valid date."""
    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE time_records SET clock_in=?,clock_out=?,break_mins=?,notes=?,edited_by=?,edited_at=? "
            f"WHERE id=? AND date(clock_in) > {_LOCK_SQL} AND date(?) > {_LOCK_SQL}",
            (clock_in, clock_out, break_mins, notes, edited_by, now, record_id, clock_in),
        )
        conn.commit()
        return cur.rowcount == 1


def delete_time_record(record_id):
    """Returns False (nothing deleted) if the record is in a locked pay period."""
    with get_conn() as conn:
        cur = conn.execute(
            f"DELETE FROM time_records WHERE id=? AND date(clock_in) > {_LOCK_SQL}", (record_id,))
        conn.commit()
        return cur.rowcount == 1


def calc_hours(record) -> float:
    """Calculate worked hours from a time_record row."""
    try:
        ci = datetime.fromisoformat(record["clock_in"])
        co = datetime.fromisoformat(record["clock_out"])
        diff = (co - ci).total_seconds() / 3600
        diff -= record["break_mins"] / 60
        return max(0.0, diff)
    except Exception:
        return 0.0


def calc_punctuality(record):
    """
    Compare clock_in time against the scheduled shift start for that user/date.
    Returns a dict:
        scheduled_start — "HH:MM" or None
        delta_minutes   — int (positive = late, negative = early, 0 = on time)
        label           — "early" | "on time" | "late" | None (no shift found)
    """
    try:
        ci = datetime.fromisoformat(record["clock_in"])
        clock_date = ci.date().isoformat()
        user_id    = record["user_id"]
    except Exception:
        return {"scheduled_start": None, "delta_minutes": 0, "label": None}

    with get_conn() as conn:
        shift = conn.execute(
            "SELECT start_time FROM shifts WHERE user_id=? AND day_date=? ORDER BY start_time LIMIT 1",
            (user_id, clock_date),
        ).fetchone()

    if not shift:
        return {"scheduled_start": None, "delta_minutes": 0, "label": None}

    try:
        sh, sm = map(int, shift["start_time"].split(":"))
        scheduled = ci.replace(hour=sh, minute=sm, second=0, microsecond=0)
        delta = int((ci - scheduled).total_seconds() // 60)
        if delta <= -1:
            label = "early"
        elif delta >= 1:
            label = "late"
        else:
            label = "on time"
        return {"scheduled_start": shift["start_time"], "delta_minutes": delta, "label": label}
    except Exception:
        return {"scheduled_start": None, "delta_minutes": 0, "label": None}


def calc_clock_out_punctuality(record):
    """
    Compare clock_out time against the scheduled shift end for that user/date.
    Returns a dict:
        scheduled_end — "HH:MM" or None
        delta_minutes — int (positive = late, negative = early, 0 = on time)
        label         — "early" | "on time" | "late" | None (no shift/no clock-out)
    """
    try:
        _co_val = record["clock_out"]
    except Exception:
        _co_val = None
    if not _co_val:
        return {"scheduled_end": None, "delta_minutes": 0, "label": None}
    try:
        co = datetime.fromisoformat(record["clock_out"])
        clock_date = co.date().isoformat()
        user_id = record["user_id"]
    except Exception:
        return {"scheduled_end": None, "delta_minutes": 0, "label": None}

    with get_conn() as conn:
        shift = conn.execute(
            "SELECT end_time FROM shifts WHERE user_id=? AND day_date=? ORDER BY start_time LIMIT 1",
            (user_id, clock_date),
        ).fetchone()

    if not shift:
        return {"scheduled_end": None, "delta_minutes": 0, "label": None}

    try:
        eh, em = map(int, shift["end_time"].split(":"))
        scheduled_end = co.replace(hour=eh, minute=em, second=0, microsecond=0)
        delta = int((co - scheduled_end).total_seconds() // 60)
        if delta <= -1:
            label = "early"
        elif delta >= 1:
            label = "late"
        else:
            label = "on time"
        return {"scheduled_end": shift["end_time"], "delta_minutes": delta, "label": label}
    except Exception:
        return {"scheduled_end": None, "delta_minutes": 0, "label": None}


def get_shift_attendance_status(today_str: str) -> dict:
    """
    Returns a dict  {shift_id: status_string}  for every shift on today_str.

    Status values
    ─────────────
    "active"      — currently clocked in, on time
    "late_active" — currently clocked in, was late
    "worked"      — clocked out, on time / early
    "late"        — clocked out, was late
    "noshow"      — shift start + buffer passed, no matching clock-in found
    None          — shift hasn't started yet (within buffer window)

    A clock-in record is matched to a specific shift when
    clock_in falls within [shift_start − 2 h, shift_start + 1.5 h].
    This means two shifts for the same person on the same day each get
    their own independent colour.
    """
    settings = get_writeup_settings()
    buffer   = settings.get("noshow_buffer_minutes", 10)
    now      = datetime.now()

    with get_conn() as conn:
        shifts = conn.execute(
            """SELECT s.id, s.user_id, s.start_time, s.end_time
               FROM shifts s
               WHERE s.day_date = ? AND s.user_id IS NOT NULL""",
            (today_str,),
        ).fetchall()

        records = conn.execute(
            """SELECT id, user_id, clock_in, clock_out, shift_id
               FROM time_records
               WHERE date(clock_in) = ?""",
            (today_str,),
        ).fetchall()

    # //Index records by shift_id (primary) and user_id (fallback for old records)//
    by_shift: dict  = {}          # shift_id → record
    user_records: dict = defaultdict(list)  # user_id → [records without shift_id]
    for r in records:
        if r["shift_id"]:
            by_shift[r["shift_id"]] = r
        else:
            user_records[r["user_id"]].append(r)

    result = {}
    for shift in shifts:
        sid = shift["id"]
        uid = shift["user_id"]

        try:
            sh, sm = map(int, shift["start_time"].split(":"))
            shift_start = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
            cutoff      = shift_start + timedelta(minutes=buffer)
        except Exception:
            result[sid] = None
            continue

        # //Find matching time record: prefer exact shift_id match, fall back to ±1h window//
        matching = by_shift.get(sid)
        if matching is None:
            for r in user_records[uid]:
                try:
                    ci = datetime.fromisoformat(r["clock_in"]).replace(second=0, microsecond=0)
                    if shift_start - timedelta(hours=1) <= ci <= shift_start + timedelta(hours=1):
                        if matching is None:
                            matching = r
                        else:
                            ci_prev = datetime.fromisoformat(matching["clock_in"]).replace(second=0, microsecond=0)
                            if abs((ci - shift_start).total_seconds()) < abs((ci_prev - shift_start).total_seconds()):
                                matching = r
                except Exception:
                    continue

        if matching:
            try:
                ci      = datetime.fromisoformat(matching["clock_in"])
                is_late = ci.strftime("%H:%M") > shift["start_time"]
                is_open = not matching["clock_out"]
                if is_open and is_late:
                    result[sid] = "late_active"
                elif is_open:
                    result[sid] = "active"
                elif is_late:
                    result[sid] = "late"
                else:
                    result[sid] = "worked"
            except Exception:
                result[sid] = "worked"
        elif now >= cutoff:
            result[sid] = "noshow"
        else:
            result[sid] = None

    return result


def get_worked_shift_ids(date_from: str, date_to: str) -> set:
    """Return set of shift IDs that have a completed (clocked-out) time record
    in the given date range.  Used to colour past shifts on the schedule."""
    with get_conn() as conn:
        # //Direct match via shift_id FK//
        by_id = conn.execute(
            """SELECT tr.shift_id
               FROM time_records tr
               WHERE tr.shift_id IS NOT NULL
                 AND tr.clock_out IS NOT NULL
                 AND date(tr.clock_in) >= ?
                 AND date(tr.clock_in) <= ?""",
            (date_from, date_to),
        ).fetchall()
        worked = {r["shift_id"] for r in by_id}

        # //Fallback: records without shift_id — match by user + approximate clock-in time//
        orphans = conn.execute(
            """SELECT tr.user_id, tr.clock_in
               FROM time_records tr
               WHERE tr.shift_id IS NULL
                 AND tr.clock_out IS NOT NULL
                 AND date(tr.clock_in) >= ?
                 AND date(tr.clock_in) <= ?""",
            (date_from, date_to),
        ).fetchall()
        if orphans:
            shifts = conn.execute(
                """SELECT id, user_id, day_date, start_time
                   FROM shifts
                   WHERE day_date >= ? AND day_date <= ? AND user_id IS NOT NULL""",
                (date_from, date_to),
            ).fetchall()
            for r in orphans:
                try:
                    ci = datetime.fromisoformat(r["clock_in"])
                    ci_day = ci.date().isoformat()
                except Exception:
                    continue
                for s in shifts:
                    if s["user_id"] != r["user_id"] or s["day_date"] != ci_day:
                        continue
                    try:
                        sh, sm = map(int, s["start_time"].split(":"))
                        shift_start = datetime.combine(ci.date(), datetime.min.time()).replace(
                            hour=sh, minute=sm
                        )
                        if abs((ci - shift_start).total_seconds()) <= 3600:
                            worked.add(s["id"])
                    except Exception:
                        continue
    return worked


def get_all_users_availability():
    """Returns {user_id: {day_of_week(str): row_dict}} for all staff."""
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM availability").fetchall()
    result = {}
    for r in rows:
        result.setdefault(str(r["user_id"]), {})[str(r["day_of_week"])] = {
            "available": r["available"],
            "preferred_start": r["preferred_start"],
            "preferred_end": r["preferred_end"],
            "note": r["note"],
        }
    return result


#
# //Login security — brute-force lockout//
#

_LOGIN_MAX_ATTEMPTS = 5
_LOGIN_LOCKOUT_MINS = 15


def record_login_failure(user_id: int) -> tuple:
    """
    Increment failed_attempts for a user.
    When the threshold is hit, set locked_until = now + lockout period.
    Returns (new_attempt_count, locked_until_str_or_None).
    """
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET failed_attempts = failed_attempts + 1 WHERE id = ?",
            (user_id,),
        )
        row = conn.execute(
            "SELECT failed_attempts FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        new_count = row["failed_attempts"] if row else 1
        locked_until = None
        if new_count >= _LOGIN_MAX_ATTEMPTS:
            locked_until = (
                datetime.utcnow() + timedelta(minutes=_LOGIN_LOCKOUT_MINS)
            ).isoformat()
            conn.execute(
                "UPDATE users SET locked_until = ? WHERE id = ?",
                (locked_until, user_id),
            )
        conn.commit()
    return new_count, locked_until


def clear_login_failures(user_id: int):
    """Reset failed attempt counter and lockout on successful login."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE id = ?",
            (user_id,),
        )
        conn.commit()


def get_account_lockout(user_id: int) -> tuple:
    """
    Returns (is_locked: bool, unlock_at: datetime | None).
    If the lockout window has passed, auto-clears the lock.
    """
    with get_conn() as conn:
        row = conn.execute(
            "SELECT locked_until FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if not row or not row["locked_until"]:
        return False, None
    try:
        unlock_at = datetime.fromisoformat(row["locked_until"])
    except Exception:
        return False, None
    if datetime.utcnow() < unlock_at:
        return True, unlock_at
    # //Lockout expired — clear it//
    clear_login_failures(user_id)
    return False, None


#
# //Overtime rules + the one overtime calculation (used everywhere)//
#

_DEFAULT_PAYROLL_RULES = {"weekly_ot_hours": 40.0, "daily_ot_hours": 0.0, "ot_multiplier": 1.5}


def get_payroll_rules() -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM payroll_settings WHERE id=1").fetchone()
    rules = dict(_DEFAULT_PAYROLL_RULES)
    if row:
        rules.update({k: float(row[k]) for k in rules})
    return rules


def update_payroll_rules(weekly_hours, daily_hours, multiplier):
    """Raises ValueError for out-of-range values; the caller shows 'invalid value'."""
    weekly, daily, mult = float(weekly_hours), float(daily_hours), float(multiplier)
    if not (0 <= weekly <= 168) or not (0 <= daily <= 24) or not (1 <= mult <= 5):
        raise ValueError("overtime rule out of range")
    with get_conn() as conn:
        conn.execute(
            "UPDATE payroll_settings SET weekly_ot_hours=?, daily_ot_hours=?, ot_multiplier=? WHERE id=1",
            (weekly, daily, mult),
        )
        conn.commit()


#
# //Payroll lock: freeze time records once a pay period has been paid//
#

# //SQL snippet: the locked-through day, or '' when nothing is locked (every date is greater than '')//
_LOCK_SQL = "COALESCE((SELECT locked_through FROM payroll_settings WHERE id=1), '')"


def get_locked_through():
    """'YYYY-MM-DD' (records starting on or before it are frozen) or None."""
    with get_conn() as conn:
        row = conn.execute("SELECT locked_through FROM payroll_settings WHERE id=1").fetchone()
    return (row["locked_through"] or None) if row else None


def is_date_locked(day):
    lock = get_locked_through()
    return bool(lock and day and str(day).replace("T", " ")[:10] <= lock)


def user_has_locked_records(user_id):
    with get_conn() as conn:
        return conn.execute(
            f"SELECT 1 FROM time_records WHERE user_id=? AND date(clock_in) <= {_LOCK_SQL} LIMIT 1",
            (user_id,),
        ).fetchone() is not None


def set_locked_through(day, today=None):
    """Lock payroll through `day`, move the lock back, or (day empty/None) remove it.
    Returns (True, None) or (False, reason)."""
    today = today or date.today()
    if day:
        try:
            d = date.fromisoformat(str(day).strip())
        except ValueError:
            return False, "That is not a valid date."
        if d >= today:
            return False, "You can only lock days that are already over (yesterday or earlier)."
        day = d.isoformat()
    else:
        day = None
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")       # // check + write as one step //
        if day:
            open_rec = conn.execute(
                """SELECT u.full_name, date(t.clock_in) AS d FROM time_records t
                   JOIN users u ON u.id=t.user_id
                   WHERE t.clock_out IS NULL AND date(t.clock_in) <= ? ORDER BY t.clock_in LIMIT 1""",
                (day,),
            ).fetchone()
            if open_rec:
                conn.rollback()
                return False, (f"Cannot lock yet: {open_rec['full_name']} is still clocked in from "
                               f"{open_rec['d']}. Close that record first.")
        conn.execute("UPDATE payroll_settings SET locked_through=? WHERE id=1", (day,))
        conn.commit()
    return True, None


def describe_payroll_rules(rules=None) -> str:
    """Plain-language rule, shown next to every payroll figure and in the CSV."""
    r = rules or get_payroll_rules()
    parts = []
    if r["weekly_ot_hours"] > 0:
        parts.append(f"over {r['weekly_ot_hours']:g} h in a Mon-Sun week")
    if r["daily_ot_hours"] > 0:
        parts.append(f"over {r['daily_ot_hours']:g} h in a day")
    when = " or ".join(parts) if parts else "no overtime rule set"
    return f"Overtime: {when}, paid at {r['ot_multiplier']:g}x"


def allocate_overtime(records, rules):
    """
    Pure function. records = iterable of (record_id, user_id, clock_in_iso, hours) for COMPLETED
    records. Returns {record_id: overtime_hours}.

    Hours are taken in time order inside each Mon-Sun week, so overtime always lands on the LAST
    hours worked. A record belongs to the day (and week) it was clocked in on.
      - daily rule : hours beyond `daily_ot_hours` on one day are overtime
      - weekly rule: of the remaining hours, those beyond `weekly_ot_hours` in the week are overtime
    Nothing here looks at scheduled shifts, so a record without a linked shift is just normal time.
    """
    weekly = rules["weekly_ot_hours"]
    daily = rules["daily_ot_hours"]
    by_week = defaultdict(list)
    for rid, uid, clock_in, hours in records:
        d = date.fromisoformat(clock_in[:10])
        by_week[(uid, d - timedelta(days=d.weekday()))].append((clock_in, rid, d, hours))

    out = {}
    for items in by_week.values():
        items.sort(key=lambda t: (t[0], t[1]))
        day_total = defaultdict(float)
        week_counted = 0.0           # hours so far that were NOT daily overtime
        for _, rid, d, h in items:
            day_ot = 0.0
            if daily > 0:
                day_ot = max(0.0, day_total[d] + h - daily) - max(0.0, day_total[d] - daily)
            rest = h - day_ot
            week_ot = 0.0
            if weekly > 0:
                week_ot = max(0.0, week_counted + rest - weekly) - max(0.0, week_counted - weekly)
            out[rid] = day_ot + week_ot
            day_total[d] += h
            week_counted += rest
    return out


def overtime_by_record(start_date, end_date, user_id=None) -> dict:
    """
    {record_id: overtime_hours} for completed records clocked in between start_date and end_date.
    Weeks are always read in full (Mon-Sun) so a pay period that cuts a week in half still gets
    the right answer.
    """
    s = date.fromisoformat(start_date)
    e = date.fromisoformat(end_date)
    recs = get_time_records(
        user_id=user_id,
        start_date=(s - timedelta(days=s.weekday())).isoformat(),
        end_date=(e + timedelta(days=6 - e.weekday())).isoformat(),
    )
    rows = [(r["id"], r["user_id"], r["clock_in"], calc_hours(r)) for r in recs if r["clock_out"]]
    return allocate_overtime(rows, get_payroll_rules())


def get_payroll_summary(start_date, end_date):
    records = get_time_records(start_date=start_date, end_date=end_date)
    # //Fetch hourly rates for all users up front//
    with get_conn() as conn:
        rate_rows = conn.execute("SELECT id, hourly_rate FROM users").fetchall()
    hourly_rates = {r["id"]: (r["hourly_rate"] or 0.0) for r in rate_rows}

    rules  = get_payroll_rules()
    mult   = rules["ot_multiplier"]
    ot_map = overtime_by_record(start_date, end_date)
    summary = {}
    for r in records:
        uid = r["user_id"]
        if uid not in summary:
            summary[uid] = {
                "user_id": uid,
                "full_name": r["full_name"],
                "username": r["username"],
                "hourly_rate": hourly_rates.get(uid, 0.0),
                "total_hours": 0.0,
                "overtime_hours": 0.0,
            }
        if r["clock_out"]:
            h  = calc_hours(r)
            ot = ot_map.get(r["id"], 0.0)
            summary[uid]["total_hours"]    += h
            summary[uid]["overtime_hours"] += ot
    for uid in summary:
        t    = summary[uid]["total_hours"]
        ot   = summary[uid]["overtime_hours"]
        reg  = max(0.0, t - ot)
        rate = summary[uid]["hourly_rate"]
        summary[uid]["regular_hours"]  = round(reg, 2)
        summary[uid]["overtime_hours"] = round(ot, 2)
        # //Overtime at the configured multiplier; if no rate set, dollar amounts will be 0//
        summary[uid]["regular_pay"]  = round(reg * rate, 2)
        summary[uid]["overtime_pay"] = round(ot * rate * mult, 2)
        summary[uid]["total_pay"]    = round(summary[uid]["regular_pay"] + summary[uid]["overtime_pay"], 2)
    return list(summary.values())


#
# //Open shifts: staff claim an unassigned shift, a manager approves//
#

# // Roles that need the matching certification (same rule as the schedule form); Opener/Closer do not //
CERT_ROLES = ["Bartender", "Barback", "Server", "Manager on Duty", "Security", "Busser", "Host"]


def strip_uncovered_note(notes):
    """Remove the system 'Uncovered: <name> is on approved time off' part from shift notes."""
    if not notes:
        return ""
    parts = [p for p in notes.split(" · ") if not p.startswith("Uncovered:")]
    return " · ".join(parts)


def _is_future(shift, now=None):
    now = now or datetime.now()
    return shift["day_date"] > now.date().isoformat() or (
        shift["day_date"] == now.date().isoformat() and shift["start_time"] > now.strftime("%H:%M")
    )


def get_open_shifts():
    """Unassigned shifts that have not started yet, soonest first."""
    now = datetime.now()
    today, now_t = now.date().isoformat(), now.strftime("%H:%M")
    with get_conn() as conn:
        return conn.execute(
            """SELECT s.*, ou.full_name AS original_name,
                      (SELECT COUNT(*) FROM shift_claims c WHERE c.shift_id=s.id AND c.status='pending') AS pending_claims
               FROM shifts s LEFT JOIN users ou ON ou.id = s.original_user_id
               WHERE s.user_id IS NULL AND (s.day_date > ? OR (s.day_date = ? AND s.start_time > ?))
               ORDER BY s.day_date, s.start_time""",
            (today, today, now_t),
        ).fetchall()


def get_claims_for_user(user_id):
    """{shift_id: (status, claim_id)} for this person's claims; the latest claim per shift wins."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, shift_id, status FROM shift_claims WHERE user_id=? ORDER BY id", (user_id,)
        ).fetchall()
    return {r["shift_id"]: (r["status"], r["id"]) for r in rows}


def get_pending_claims():
    """Pending claims on shifts that are still open and in the future, oldest claim first."""
    now = datetime.now()
    today, now_t = now.date().isoformat(), now.strftime("%H:%M")
    with get_conn() as conn:
        return conn.execute(
            """SELECT c.*, u.full_name AS claimant_name, u.username AS claimant_username
               FROM shift_claims c
               JOIN shifts s ON s.id = c.shift_id
               JOIN users  u ON u.id = c.user_id
               WHERE c.status='pending' AND s.user_id IS NULL
                 AND (s.day_date > ? OR (s.day_date = ? AND s.start_time > ?))
               ORDER BY c.created_at, c.id""",
            (today, today, now_t),
        ).fetchall()


def get_declined_claims():
    """Declined claims on shifts that are still open and in the future (managers may reconsider them)."""
    now = datetime.now()
    today, now_t = now.date().isoformat(), now.strftime("%H:%M")
    with get_conn() as conn:
        return conn.execute(
            """SELECT c.*, u.full_name AS claimant_name, s.day_date, s.start_time, s.end_time, s.role_label
               FROM shift_claims c
               JOIN shifts s ON s.id = c.shift_id
               JOIN users  u ON u.id = c.user_id
               WHERE c.status='rejected' AND s.user_id IS NULL
                 AND (s.day_date > ? OR (s.day_date = ? AND s.start_time > ?))
                 AND c.id = (SELECT MAX(id) FROM shift_claims WHERE shift_id=c.shift_id AND user_id=c.user_id)
               ORDER BY s.day_date, s.start_time, c.id""",
            (today, today, now_t),
        ).fetchall()


def count_pending_claims():
    return len(get_pending_claims())


def count_claimable_open_shifts(user_id):
    """How many open shifts this person could claim right now (nav badge for staff)."""
    mine = get_claims_for_user(user_id)
    return sum(1 for sh in get_open_shifts()
               if (mine.get(sh["id"]) or (None,))[0] not in ("pending", "rejected") and not claim_blocker(user_id, sh))


def on_approved_leave(user_id, day_date):
    with get_conn() as conn:
        return conn.execute(
            """SELECT 1 FROM leave_requests
               WHERE user_id=? AND status='approved' AND ? BETWEEN date_from AND date_to LIMIT 1""",
            (user_id, day_date),
        ).fetchone() is not None


def get_approved_leave_map():
    """{user_id: [[date_from, date_to], ...]} for approved leave that has not ended yet (for the shift form)."""
    out = {}
    with get_conn() as conn:
        for r in conn.execute(
            "SELECT user_id, date_from, date_to FROM leave_requests WHERE status='approved' AND date_to >= ?",
            (date.today().isoformat(),),
        ).fetchall():
            out.setdefault(r["user_id"], []).append([r["date_from"], r["date_to"]])
    return out


def claim_blocker(user_id, shift):
    """
    Why this person cannot take this shift, or None if they can. Used both to hide the Claim button
    and again at approval time, because things change between claim and approval.
    """
    if shift["user_id"] is not None:
        return "This shift has already been filled."
    if not _is_future(shift):
        return "This shift has already started."
    with get_conn() as conn:
        u = conn.execute("SELECT active FROM users WHERE id=?", (user_id,)).fetchone()
    if not u or not u["active"]:
        return "This account is not active."
    role = shift["role_label"]
    if role in CERT_ROLES and role not in get_user_certs(user_id):
        return f"Requires the {role} certification."
    if on_approved_leave(user_id, shift["day_date"]):
        return "You have approved time off that day."
    if check_shift_overlap(user_id, shift["day_date"], shift["start_time"], shift["end_time"]):
        return "You already have a shift at that time."
    return None


def create_shift_claim(shift_id, user_id):
    """Returns (claim_id, None) or (None, reason)."""
    shift = get_shift_by_id(shift_id)
    if not shift:
        return None, "Shift not found."
    why = claim_blocker(user_id, shift)
    if why:
        return None, why
    with get_conn() as conn:
        prior = conn.execute(
            "SELECT status FROM shift_claims WHERE shift_id=? AND user_id=? ORDER BY id DESC LIMIT 1",
            (shift_id, user_id),
        ).fetchone()
        if prior and prior["status"] == "pending":
            return None, "You have already claimed this shift."
        if prior and prior["status"] == "rejected":
            return None, "A manager already declined your claim for this shift."
        try:
            cur = conn.execute("INSERT INTO shift_claims (shift_id, user_id) VALUES (?,?)", (shift_id, user_id))
            conn.commit()
        except sqlite3.IntegrityError:                   # two clicks at once: the unique index wins
            return None, "You have already claimed this shift."
        claim_id = cur.lastrowid
        who = conn.execute("SELECT full_name FROM users WHERE id=?", (user_id,)).fetchone()["full_name"]
        managers = conn.execute(
            "SELECT id FROM users WHERE role IN ('admin','manager') AND active=1 AND id<>?", (user_id,)
        ).fetchall()
    for m in managers:
        create_notification(
            m["id"],
            f"{who} wants to pick up the {shift['role_label'] or 'open'} shift on "
            f"{shift['day_date']} {shift['start_time']}–{shift['end_time']}.",
            link="/open-shifts",
        )
    return claim_id, None


def withdraw_shift_claim(claim_id, user_id):
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE shift_claims SET status='withdrawn' WHERE id=? AND user_id=? AND status='pending'",
            (claim_id, user_id),
        )
        conn.commit()
        return cur.rowcount == 1


def _shift_label(shift):
    return f"{shift['role_label'] or 'open'} shift on {shift['day_date']} {shift['start_time']}–{shift['end_time']}"


def _resolve_claims_after_assignment(shift_id, assigned_user_id, reviewer_id=None):
    """The shift now has an owner: that person's pending claim is approved, everyone else's is closed."""
    shift = get_shift_by_id(shift_id)
    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        pending = conn.execute(
            "SELECT id, user_id FROM shift_claims WHERE shift_id=? AND status='pending'", (shift_id,)
        ).fetchall()
        for c in pending:
            status = "approved" if c["user_id"] == assigned_user_id else "closed"
            conn.execute(
                "UPDATE shift_claims SET status=?, reviewed_by=?, reviewed_at=? WHERE id=?",
                (status, reviewer_id, now, c["id"]),
            )
        conn.commit()
    label = _shift_label(shift) if shift else "shift"
    for c in pending:
        if c["user_id"] == assigned_user_id:
            create_notification(c["user_id"], f"Your claim was approved: you are working the {label}.", link="/schedule")
        else:
            create_notification(c["user_id"], f"The {label} was given to someone else.", link="/open-shifts")


def approve_shift_claim(claim_id, reviewer_id):
    """Returns (True, message) or (False, reason). Safe against two managers approving at once."""
    with get_conn() as conn:
        claim = conn.execute("SELECT * FROM shift_claims WHERE id=?", (claim_id,)).fetchone()
    if not claim:
        return False, "Claim not found."
    if claim["status"] != "pending":
        return False, "This claim was already handled."
    shift = get_shift_by_id(claim["shift_id"])
    if not shift:
        return False, "Shift not found."
    why = claim_blocker(claim["user_id"], shift)
    if why:
        return False, f"Cannot approve: {why}"
    notes = strip_uncovered_note(shift["notes"])
    with get_conn() as conn:
        cur = conn.execute(                              # only succeeds while the shift is still unassigned
            "UPDATE shifts SET user_id=?, notes=? WHERE id=? AND user_id IS NULL",
            (claim["user_id"], notes, shift["id"]),
        )
        conn.commit()
        if cur.rowcount != 1:
            return False, "Someone else was just assigned to this shift."
    _update_fair_tracking(shift["id"], shift["day_date"], shift["end_time"])
    _resolve_claims_after_assignment(shift["id"], claim["user_id"], reviewer_id)
    return True, "Claim approved."


def reject_shift_claim(claim_id, reviewer_id):
    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        claim = conn.execute("SELECT * FROM shift_claims WHERE id=? AND status='pending'", (claim_id,)).fetchone()
        if not claim:
            return False
        conn.execute(
            "UPDATE shift_claims SET status='rejected', reviewed_by=?, reviewed_at=? WHERE id=?",
            (reviewer_id, now, claim_id),
        )
        conn.commit()
    shift = get_shift_by_id(claim["shift_id"])
    create_notification(
        claim["user_id"],
        f"Your claim for the {_shift_label(shift) if shift else 'shift'} was not approved.",
        link="/open-shifts",
    )
    return True


def reconsider_shift_claim(claim_id, reviewer_id):
    """Put a declined claim back to pending. Returns (True, message) or (False, reason)."""
    with get_conn() as conn:
        claim = conn.execute("SELECT * FROM shift_claims WHERE id=?", (claim_id,)).fetchone()
    if not claim or claim["status"] != "rejected":
        return False, "Only a declined claim can be reconsidered."
    shift = get_shift_by_id(claim["shift_id"])
    if not shift:
        return False, "Shift not found."
    why = claim_blocker(claim["user_id"], shift)
    if why:
        return False, f"Cannot reconsider: {why}"
    with get_conn() as conn:
        try:
            cur = conn.execute(           # only if still declined (two managers clicking at once)
                "UPDATE shift_claims SET status='pending', reviewed_by=NULL, reviewed_at=NULL "
                "WHERE id=? AND status='rejected'", (claim_id,))
            conn.commit()
        except sqlite3.IntegrityError:    # they already have another pending claim on it
            return False, "This person already has a pending claim for that shift."
        if cur.rowcount != 1:
            return False, "This claim was already handled."
    create_notification(
        claim["user_id"],
        f"A manager is reconsidering your claim for the {_shift_label(shift)}.",
        link="/open-shifts",
    )
    return True, "Claim moved back to review."


def claim_review_info(shift, user_id):
    """Facts a manager wants beside a claim: hours that week, overtime, availability."""
    week_hours = get_weekly_hours(user_id, shift["week_start"])
    sh, sm = map(int, shift["start_time"].split(":"))
    eh, em = map(int, shift["end_time"].split(":"))
    add = ((eh * 60 + em) - (sh * 60 + sm)) / 60
    if add < 0:
        add += 24
    limit = get_payroll_rules()["weekly_ot_hours"]
    dow = date.fromisoformat(shift["day_date"]).weekday()
    av = get_availability_map().get(user_id, {}).get(dow)
    return {
        "week_hours_now": round(week_hours, 1),
        "week_hours_after": round(week_hours + add, 1),
        "ot_limit": limit,
        "over_limit": limit > 0 and week_hours + add > limit,
        "marked_unavailable": bool(av) and not av["available"],
    }


#
# //Swap Requests//
#

def create_swap_request(requester_id, target_id, shift_id, target_shift_id, reason):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO swap_requests (requester_id,target_id,shift_id,target_shift_id,reason) VALUES (?,?,?,?,?)",
            (requester_id, target_id, shift_id, target_shift_id, reason),
        )
        conn.commit()
        swap_id = cur.lastrowid

    requester = get_user_by_id(requester_id)
    requester_name = requester["full_name"] if requester else "Someone"
    create_notification(
        target_id,
        f"{requester_name} has requested a shift swap with you.",
        link="/swaps",
    )
    return swap_id


def get_swap_requests(status=None, user_id=None):
    with get_conn() as conn:
        q = """SELECT sr.*,
                      req.full_name as requester_name,
                      tgt.full_name as target_name,
                      s.day_date, s.start_time, s.end_time, s.role_label,
                      rev.full_name as reviewer_name
               FROM swap_requests sr
               JOIN users req ON req.id=sr.requester_id
               JOIN users tgt ON tgt.id=sr.target_id
               JOIN shifts s ON s.id=sr.shift_id
               LEFT JOIN users rev ON rev.id=sr.reviewed_by
               WHERE 1=1"""
        params = []
        if status:
            q += " AND sr.status=?"
            params.append(status)
        if user_id:
            q += " AND (sr.requester_id=? OR sr.target_id=?)"
            params.extend([user_id, user_id])
        q += " ORDER BY sr.created_at DESC"
        return conn.execute(q, params).fetchall()


def review_swap_request(swap_id, status, reviewed_by):
    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        swap = conn.execute("SELECT * FROM swap_requests WHERE id=?", (swap_id,)).fetchone()
        conn.execute(
            "UPDATE swap_requests SET status=?,reviewed_by=?,reviewed_at=? WHERE id=?",
            (status, reviewed_by, now, swap_id),
        )
        # //If approved, swap the shifts//
        if status == "approved" and swap:
            conn.execute(
                "UPDATE shifts SET user_id=? WHERE id=?",
                (swap["target_id"], swap["shift_id"]),
            )
            if swap["target_shift_id"]:
                conn.execute(
                    "UPDATE shifts SET user_id=? WHERE id=?",
                    (swap["requester_id"], swap["target_shift_id"]),
                )
        conn.commit()

    # //Rebuild fair-tracking rows for reassigned shifts so stats stay accurate//
    if status == "approved" and swap:
        shift1 = get_shift_by_id(swap["shift_id"])
        if shift1:
            _update_fair_tracking(shift1["id"], shift1["day_date"], shift1["end_time"])
        if swap["target_shift_id"]:
            shift2 = get_shift_by_id(swap["target_shift_id"])
            if shift2:
                _update_fair_tracking(shift2["id"], shift2["day_date"], shift2["end_time"])

    if swap:
        verb = "approved" if status == "approved" else "rejected"
        create_notification(
            swap["requester_id"],
            f"Your swap request has been {verb}.",
            link="/swaps",
        )
        create_notification(
            swap["target_id"],
            f"A swap request involving you has been {verb}.",
            link="/swaps",
        )


def respond_swap_as_target(swap_id: int, target_id: int, accepted: bool) -> bool:
    """
    Called when the target employee accepts or rejects a swap request.
    Returns True on success, False if swap not found / already responded.

    Status machine:
      created          → status='pending',  target_status=NULL  (awaiting target)
      target accepts   → status='pending',  target_status='accepted'  (awaiting admin)
      target rejects   → status='rejected', target_status='rejected'  (closed)
      admin approves   → status='approved', target_status='accepted'
      admin rejects    → status='rejected', target_status='accepted'
    """
    with get_conn() as conn:
        swap = conn.execute(
            "SELECT * FROM swap_requests WHERE id=? AND target_id=?",
            (swap_id, target_id),
        ).fetchone()
        if not swap:
            return False
        # //Only respond once, and only when still awaiting target//
        if swap["target_status"] is not None:
            return False
        if swap["status"] != "pending":
            return False

        new_target_status = "accepted" if accepted else "rejected"
        new_status = "rejected" if not accepted else "pending"
        conn.execute(
            "UPDATE swap_requests SET target_status=?, status=? WHERE id=?",
            (new_target_status, new_status, swap_id),
        )
        conn.commit()

    target = get_user_by_id(target_id)
    target_name = target["full_name"] if target else "Your colleague"
    if accepted:
        create_notification(
            swap["requester_id"],
            f"{target_name} accepted your swap request — awaiting admin approval.",
            link="/swaps",
        )
    else:
        create_notification(
            swap["requester_id"],
            f"{target_name} declined your swap request.",
            link="/swaps",
        )
    return True


#
# //Tips//
#



def _tip_snapshot(conn, tip_id) -> str:
    """JSON snapshot of a tip record + distributions for the audit log."""
    tip = conn.execute("SELECT * FROM tip_records WHERE id=?", (tip_id,)).fetchone()
    dists = conn.execute(
        """SELECT td.*, u.full_name, u.role as user_role
           FROM tip_distributions td JOIN users u ON u.id=td.user_id
           WHERE td.tip_id=?""",
        (tip_id,),
    ).fetchall()
    return json.dumps({
        "tip": dict(tip) if tip else {},
        "distributions": [dict(d) for d in dists],
    })


def _write_tip_audit(conn, tip_id, action, actor_id, actor_name, note, snapshot):
    conn.execute(
        """INSERT INTO tip_audit_log (tip_id, action, actor_id, actor_name, note, snapshot)
           VALUES (?,?,?,?,?,?)""",
        (tip_id, action, actor_id, actor_name, note, snapshot),
    )


def _compute_tip_shares(distributions, total_tips):
    total_hours = sum(d["hours"] for d in distributions)
    shares = []
    for d in distributions:
        raw = (d["hours"] / total_hours * total_tips) if total_hours > 0 else 0
        shares.append({
            "user_id": d["user_id"],
            "hours": d["hours"],
            "share": round(raw, 2),
            "role_snapshot": d.get("role_snapshot", ""),
        })
    remainder = round(total_tips - sum(s["share"] for s in shares), 2)
    if remainder and shares:
        top = max(shares, key=lambda s: s["hours"])
        top["share"] = round(top["share"] + remainder, 2)
    return shares


def create_tip_record(tip_date, total_tips, distributions, created_by, note=""):
    """distributions: list of {user_id, hours[, role_snapshot]}"""
    with get_conn() as conn:
        user_roles = {r["id"]: r["role"] for r in conn.execute("SELECT id, role FROM users").fetchall()}
        actor = conn.execute("SELECT full_name FROM users WHERE id=?", (created_by,)).fetchone()
        actor_name = actor["full_name"] if actor else str(created_by)
        for d in distributions:
            if not d.get("role_snapshot"):
                d["role_snapshot"] = user_roles.get(d["user_id"], "")

        cur = conn.execute(
            "INSERT INTO tip_records (tip_date, total_tips, created_by, note) VALUES (?,?,?,?)",
            (tip_date, total_tips, created_by, note or ""),
        )
        tip_id = cur.lastrowid

        for s in _compute_tip_shares(distributions, total_tips):
            conn.execute(
                "INSERT INTO tip_distributions (tip_id,user_id,hours,share,role_snapshot) VALUES (?,?,?,?,?)",
                (tip_id, s["user_id"], s["hours"], s["share"], s["role_snapshot"]),
            )

        snapshot = _tip_snapshot(conn, tip_id)
        _write_tip_audit(conn, tip_id, "created", created_by, actor_name, note, snapshot)
        conn.commit()
        return tip_id


def get_tip_records():
    with get_conn() as conn:
        return conn.execute(
            """SELECT tr.*, u.full_name as creator
               FROM tip_records tr
               LEFT JOIN users u ON u.id=tr.created_by
               ORDER BY tr.tip_date DESC""",
        ).fetchall()


def get_tip_distributions(tip_id):
    with get_conn() as conn:
        return conn.execute(
            """SELECT td.*, u.full_name
               FROM tip_distributions td
               JOIN users u ON u.id=td.user_id
               WHERE td.tip_id=?
               ORDER BY td.share DESC, u.full_name""",
            (tip_id,),
        ).fetchall()


#
# //Audit log (who changed what)//
#

AUDIT_CATEGORIES = [
    ("time_record", "Time records"),
    ("user",        "Accounts"),
    ("settings",    "Settings"),
    ("leave",       "Time off"),
    ("swap",        "Swaps"),
    ("claim",       "Open shifts"),
    ("shift",       "Schedule"),
    ("writeup",     "Write-ups"),
    ("payroll",     "Payroll lock"),
    ("device",      "Devices"),
    ("system",      "System"),
]


def log_audit(actor_id, actor_name, action, summary, target_type=None, target_id=None,
              target_label=None, details=None):
    """Append one audit entry. Never raises: a failure here must not break the action
    that was just carried out (it is logged to barboard.log instead)."""
    try:
        blob = None
        if details is not None:
            blob = json.dumps(details, ensure_ascii=False, default=str)[:8000]
        with get_conn() as conn:
            conn.execute(
                """INSERT INTO audit_log (actor_id, actor_name, action, target_type, target_id,
                                          target_label, summary, details)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (actor_id, actor_name or "System", action, target_type, target_id,
                 target_label, (summary or action)[:500], blob),
            )
            conn.commit()
        return True
    except Exception:
        logging.exception("audit log write failed (%s)", action)
        return False


def _audit_where(category=None, actor_id=None, q=None, date_from=None, date_to=None):
    where, params = [], []
    if category:
        where.append("action LIKE ? ESCAPE '\\'")
        params.append(category.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + ".%")
    if actor_id:
        where.append("actor_id = ?")
        params.append(actor_id)
    if q:
        needle = q.strip().lower()
        where.append("(instr(lower(summary),?)>0 OR instr(lower(COALESCE(target_label,'')),?)>0 "
                     "OR instr(lower(actor_name),?)>0)")
        params += [needle, needle, needle]
    if date_from:
        where.append("substr(created_at,1,10) >= ?")
        params.append(date_from)
    if date_to:
        where.append("substr(created_at,1,10) <= ?")
        params.append(date_to)
    return ("WHERE " + " AND ".join(where)) if where else "", params


def get_audit_log(category=None, actor_id=None, q=None, date_from=None, date_to=None,
                  page=1, per_page=50):
    """Newest first. Returns (rows, total_matching)."""
    clause, params = _audit_where(category, actor_id, q, date_from, date_to)
    page = max(1, int(page or 1))
    with get_conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM audit_log {clause}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM audit_log {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
            params + [per_page, (page - 1) * per_page],
        ).fetchall()
    return rows, total


def export_audit_log(category=None, actor_id=None, q=None, date_from=None, date_to=None, limit=100000):
    """Every matching entry, oldest first (for the CSV download). Capped so one click can't exhaust memory."""
    clause, params = _audit_where(category, actor_id, q, date_from, date_to)
    with get_conn() as conn:
        return conn.execute(
            f"SELECT * FROM audit_log {clause} ORDER BY id ASC LIMIT ?", params + [limit]
        ).fetchall()


def get_audit_actors():
    """(actor_id, name) pairs that appear in the log, for the filter drop-down."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT actor_id, actor_name FROM audit_log WHERE actor_id IS NOT NULL "
            "GROUP BY actor_id ORDER BY MAX(id) DESC"
        ).fetchall()


def get_tip_audit_log(tip_id=None):
    """Return audit entries for one tip (tip_id given) or all tips (tip_id=None)."""
    with get_conn() as conn:
        if tip_id is not None:
            return conn.execute(
                "SELECT * FROM tip_audit_log WHERE tip_id=? ORDER BY created_at ASC",
                (tip_id,),
            ).fetchall()
        return conn.execute(
            "SELECT * FROM tip_audit_log ORDER BY created_at DESC",
        ).fetchall()


def delete_tip_record(tip_id, actor_id=None, actor_name=""):
    with get_conn() as conn:
        snapshot = _tip_snapshot(conn, tip_id)
        _write_tip_audit(conn, tip_id, "deleted", actor_id, actor_name or "unknown", None, snapshot)
        conn.execute("DELETE FROM tip_records WHERE id=?", (tip_id,))
        conn.commit()


def update_tip_record(tip_id, tip_date, total_tips, distributions, actor_id=None, actor_name="", note=""):
    """Replace distributions wholesale and update header fields."""
    with get_conn() as conn:
        user_roles = {r["id"]: r["role"] for r in conn.execute("SELECT id, role FROM users").fetchall()}
        for d in distributions:
            if not d.get("role_snapshot"):
                d["role_snapshot"] = user_roles.get(d["user_id"], "")

        conn.execute(
            "UPDATE tip_records SET tip_date=?, total_tips=?, note=? WHERE id=?",
            (tip_date, total_tips, note or "", tip_id),
        )
        conn.execute("DELETE FROM tip_distributions WHERE tip_id=?", (tip_id,))

        for s in _compute_tip_shares(distributions, total_tips):
            conn.execute(
                "INSERT INTO tip_distributions (tip_id,user_id,hours,share,role_snapshot) VALUES (?,?,?,?,?)",
                (tip_id, s["user_id"], s["hours"], s["share"], s["role_snapshot"]),
            )

        snapshot = _tip_snapshot(conn, tip_id)
        _write_tip_audit(conn, tip_id, "edited", actor_id, actor_name or "unknown", note, snapshot)
        conn.commit()


#
# //Notifications//
#

def create_notification(user_id, message, link=None):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO notifications (user_id, message, link) VALUES (?,?,?)",
            (user_id, message, link),
        )
        conn.commit()


def get_notifications(user_id, unread_only=False):
    with get_conn() as conn:
        q = "SELECT * FROM notifications WHERE user_id=?"
        if unread_only:
            q += " AND read=0"
        q += " ORDER BY created_at DESC LIMIT 50"
        return conn.execute(q, (user_id,)).fetchall()


def count_unread_notifications(user_id):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) as n FROM notifications WHERE user_id=? AND read=0",
            (user_id,),
        ).fetchone()
        return row["n"] if row else 0


def mark_notifications_read(user_id):
    with get_conn() as conn:
        conn.execute(
            "UPDATE notifications SET read=1 WHERE user_id=?",
            (user_id,),
        )
        conn.commit()


def reset_user_pin(user_id):
    with get_conn() as conn:
        conn.execute("UPDATE users SET pin='' WHERE id=?", (user_id,))
        conn.commit()


#
# //Writeup Settings//
#

def get_writeup_settings():
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM writeup_settings WHERE id=1").fetchone()
        return dict(row) if row else {"suspension_threshold": 3, "suspension_enabled": 1, "noshow_buffer_minutes": 10, "lateness_minutes": 15}


def update_writeup_settings(threshold, enabled, noshow_buffer_minutes=10, lateness_minutes=15):
    with get_conn() as conn:
        conn.execute(
            "UPDATE writeup_settings SET suspension_threshold=?, suspension_enabled=?, noshow_buffer_minutes=?, lateness_minutes=? WHERE id=1",
            (threshold, 1 if enabled else 0, max(0, int(noshow_buffer_minutes)), max(0, int(lateness_minutes))),
        )
        conn.commit()


#
# //Writeups//
#

def get_writeups(user_id=None, page=1, per_page=50, status="issued"):
    offset = (max(1, page) - 1) * per_page
    with get_conn() as conn:
        q = """SELECT w.*, u.full_name as staff_name, u.username,
                      iss.full_name as issuer_name
               FROM writeups w
               JOIN users u ON u.id=w.user_id
               JOIN users iss ON iss.id=w.issued_by
               WHERE w.status=?"""
        params = [status]
        if user_id:
            q += " AND w.user_id=?"
            params.append(user_id)
        q += " ORDER BY w.created_at DESC LIMIT ? OFFSET ?"
        params.extend([per_page, offset])
        return conn.execute(q, params).fetchall()


def count_all_writeups(user_id=None):
    with get_conn() as conn:
        q = "SELECT COUNT(*) as n FROM writeups WHERE status='issued'"
        params = []
        if user_id:
            q += " AND user_id=?"
            params.append(user_id)
        row = conn.execute(q, params).fetchone()
        return row["n"] if row else 0


def count_writeups(user_id):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) as n FROM writeups WHERE user_id=? AND status='issued'", (user_id,)
        ).fetchone()
        return row["n"] if row else 0


def _system_user_id():
    # //Accountable id stored on auto-detected drafts: the lowest-id admin//
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
    return row["id"] if row else 1


def _apply_writeup_consequences(user_id):
    """Run when a writeup takes effect: suspension check plus staff notification. Returns suspended: bool."""
    settings = get_writeup_settings()
    suspended = False
    if settings["suspension_enabled"]:
        total = count_writeups(user_id)
        if total >= settings["suspension_threshold"]:
            with get_conn() as conn:
                conn.execute("UPDATE users SET active=0 WHERE id=?", (user_id,))
                conn.commit()
            suspended = True
            create_notification(
                user_id,
                "Your account has been suspended due to multiple writeups. Please contact your manager.",
            )

    create_notification(
        user_id,
        "You have received a writeup. Please speak with your manager.",
        link="/writeups/mine",
    )
    return suspended


def _notify_managers_of_draft(target, late_minutes, shift_date):
    name = target["full_name"] if target else "A staff member"
    what = "no-show" if late_minutes == -1 else f"{late_minutes} min late"
    with get_conn() as conn:
        managers = conn.execute(
            "SELECT id FROM users WHERE role IN ('admin','manager') AND active=1"
        ).fetchall()
    for m in managers:
        if target and m["id"] == target["id"]:
            continue
        create_notification(
            m["id"],
            f"Writeup draft for {name} ({what}, {shift_date}) needs your review.",
            link="/writeups",
        )


def create_writeup(user_id, issued_by, notes, late_minutes=None, shift_date=None, status="issued"):
    """
    Create a writeup. Returns (writeup_id, suspended: bool).

    status="issued" takes effect at once: it counts toward suspension and notifies the staff member.
    status="draft" is for auto-detected events. It is stored only: staff cannot see it, it never
    counts toward suspension, and nobody but managers is told, until confirm_writeup() is called.

    Admin accounts can never be written up — enforced here as a hard backstop
    regardless of caller.
    """
    target = get_user_by_id(user_id)
    if target and target["role"] == "admin":
        return None, False

    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO writeups (user_id, issued_by, notes, late_minutes, shift_date, status) VALUES (?,?,?,?,?,?)",
            (user_id, issued_by, notes or "", late_minutes, shift_date, status),
        )
        conn.commit()
        writeup_id = cur.lastrowid

    if status == "draft":
        _notify_managers_of_draft(target, late_minutes, shift_date)
        return writeup_id, False

    return writeup_id, _apply_writeup_consequences(user_id)


def get_writeup(writeup_id):
    with get_conn() as conn:
        return conn.execute("SELECT * FROM writeups WHERE id=?", (writeup_id,)).fetchone()


def get_writeup_drafts():
    with get_conn() as conn:
        return conn.execute(
            """SELECT w.*, u.full_name as staff_name, u.username
               FROM writeups w
               JOIN users u ON u.id=w.user_id
               WHERE w.status='draft'
               ORDER BY w.created_at DESC"""
        ).fetchall()


def count_writeup_drafts():
    with get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) as n FROM writeups WHERE status='draft'").fetchone()
        return row["n"] if row else 0


def confirm_writeup(writeup_id, reviewer_id):
    """
    Turn a draft into an issued writeup, attributed to the confirming manager.
    Returns (user_id, suspended), or (None, False) if the writeup is not a draft any more.
    """
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE writeups SET status='issued', issued_by=?, reviewed_by=?, reviewed_at=datetime('now') "
            "WHERE id=? AND status='draft'",
            (reviewer_id, reviewer_id, writeup_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None, False
        user_id = conn.execute("SELECT user_id FROM writeups WHERE id=?", (writeup_id,)).fetchone()["user_id"]
    return user_id, _apply_writeup_consequences(user_id)


def dismiss_writeup(writeup_id, reviewer_id):
    """Reject a draft. The row is kept (hidden) so detection does not re-create it. Returns True if dismissed."""
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE writeups SET status='dismissed', reviewed_by=?, reviewed_at=datetime('now') "
            "WHERE id=? AND status='draft'",
            (reviewer_id, writeup_id),
        )
        conn.commit()
        return cur.rowcount > 0


def delete_writeup(writeup_id, reviewer_id=None):
    with get_conn() as conn:
        # //Auto-detectable rows (late/no-show) are kept as 'dismissed' so detection does not re-create them next minute//
        conn.execute(
            "UPDATE writeups SET status='dismissed', reviewed_by=?, reviewed_at=datetime('now') "
            "WHERE id=? AND late_minutes IS NOT NULL",
            (reviewer_id, writeup_id),
        )
        conn.execute("DELETE FROM writeups WHERE id=? AND late_minutes IS NULL", (writeup_id,))
        conn.commit()


def unlock_user(user_id):
    """Reactivate a suspended user (admin manual unlock)."""
    with get_conn() as conn:
        conn.execute("UPDATE users SET active=1 WHERE id=?", (user_id,))
        conn.commit()
    create_notification(
        user_id,
        "Your account has been unlocked by an admin. You may now log in again.",
    )


def check_and_draft_lateness_writeup(user_id, clock_in_dt: datetime):
    """
    Called after a successful clock-in. Finds the scheduled shift for today,
    calculates how many minutes late the clock-in is, and creates a DRAFT writeup
    (needs manager confirmation) if late_minutes >= writeup_settings.lateness_minutes
    (0 = disabled). Returns (late_minutes, writeup_id) or (0, None).
    """
    today = clock_in_dt.date().isoformat()
    with get_conn() as conn:
        shift = conn.execute(
            "SELECT * FROM shifts WHERE user_id=? AND day_date=? ORDER BY start_time LIMIT 1",
            (user_id, today),
        ).fetchone()
    if not shift:
        return 0, None

    try:
        sh, sm = map(int, shift["start_time"].split(":"))
        shift_start = clock_in_dt.replace(hour=sh, minute=sm, second=0, microsecond=0)
    except Exception:
        return 0, None

    late_minutes = int((clock_in_dt - shift_start).total_seconds() // 60)
    if late_minutes <= 0:
        return 0, None

    settings = get_writeup_settings()
    threshold = settings.get("lateness_minutes", 15)
    if threshold <= 0 or late_minutes < threshold:
        return late_minutes, None

    # //Don't double-writeup: skip if a writeup already exists for this user today//
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id FROM writeups WHERE user_id=? AND shift_date=? LIMIT 1",
            (user_id, today),
        ).fetchone()
    if existing:
        return late_minutes, None

    writeup_id, _ = create_writeup(
        user_id=user_id,
        issued_by=_system_user_id(),   # placeholder until a manager confirms; confirm_writeup() replaces it
        notes=f"Auto-detected: clocked in {late_minutes} minute(s) late.",
        late_minutes=late_minutes,
        shift_date=today,
        status="draft",
    )
    return late_minutes, writeup_id


def get_no_shows(check_date: str = None, buffer_minutes: int = 0):
    """
    Return shifts where the person never clocked in at all.

    A no-show is determined by the START time: once shift_start + buffer_minutes
    has passed with no clock-in recorded, it is a no-show. The end time is
    irrelevant — if someone hasn't shown up by the time their shift starts
    (plus a small buffer), they are not coming.

    buffer_minutes: short delay after shift START before flagging (default 0).
    Auto-issue uses the saved noshow_buffer_minutes setting.

    All times are compared as naive local time — no UTC conversion.

    Each result dict:
        shift           — the shift row dict (includes full_name, username)
        already_flagged — True if a no-show writeup record exists (draft, issued or dismissed)
        writeup_status  — 'draft' / 'issued' / 'dismissed' / None
    """
    if check_date is None:
        check_date = date.today().isoformat()

    earliest  = (date.fromisoformat(check_date) - timedelta(days=90)).isoformat()
    now_local = datetime.now()

    with get_conn() as conn:
        shifts = conn.execute(
            """SELECT s.*, u.full_name, u.username
               FROM shifts s
               JOIN users u ON u.id = s.user_id
               WHERE s.day_date >= ? AND s.day_date <= ?
                 AND s.user_id IS NOT NULL
                 AND u.active = 1
                 AND NOT EXISTS (
                     SELECT 1 FROM leave_requests lr
                     WHERE lr.user_id = s.user_id AND lr.status = 'approved'
                       AND s.day_date BETWEEN lr.date_from AND lr.date_to
                 )
               ORDER BY s.day_date DESC, s.start_time""",
            (earliest, check_date),
        ).fetchall()

        no_shows = []
        for s in shifts:
            try:
                sh, sm = map(int, s["start_time"].split(":"))
            except Exception:
                continue

            shift_day = date.fromisoformat(s["day_date"])

            if shift_day < now_local.date():
                # //Past day — shift start has definitely passed//
                pass
            elif shift_day == now_local.date():
                # //Today — flag once shift_start + buffer has passed//
                cutoff = datetime(shift_day.year, shift_day.month, shift_day.day,
                                  sh, sm) + timedelta(minutes=buffer_minutes)
                if now_local < cutoff:
                    continue
            else:
                continue  # future date — skip

            # //Did they clock in at any point on the shift date (or next day for overnight)?//
            next_day = (shift_day + timedelta(days=1)).isoformat()
            record = conn.execute(
                """SELECT id FROM time_records
                   WHERE user_id = ?
                     AND (date(clock_in) = ? OR date(clock_in) = ?)""",
                (s["user_id"], s["day_date"], next_day),
            ).fetchone()
            if record:
                continue  # they showed up (late clock-in = lateness writeup, not no-show)

            already = conn.execute(
                """SELECT id, status FROM writeups
                   WHERE user_id = ? AND shift_date = ? AND late_minutes = -1
                   ORDER BY id DESC LIMIT 1""",
                (s["user_id"], s["day_date"]),
            ).fetchone()

            no_shows.append({
                "shift": dict(s),
                "already_flagged": already is not None,
                "writeup_id": already["id"] if already else None,
                "writeup_status": already["status"] if already else None,
            })

    return no_shows


def issue_no_show_writeup(shift_user_id, shift_date, issued_by):
    """
    Manager-issued no-show writeup, effective at once. Uses sentinel late_minutes=-1 to distinguish from lateness.
    If the background job already drafted one for this shift, that draft is confirmed instead of duplicated.
    """
    with get_conn() as conn:
        existing = conn.execute(
            """SELECT id, status FROM writeups
               WHERE user_id = ? AND shift_date = ? AND late_minutes = -1 AND status IN ('draft','issued')
               ORDER BY id DESC LIMIT 1""",
            (shift_user_id, shift_date),
        ).fetchone()
    if existing:
        if existing["status"] == "draft":
            _, suspended = confirm_writeup(existing["id"], issued_by)
            return existing["id"], suspended
        return existing["id"], False

    writeup_id, suspended = create_writeup(
        user_id=shift_user_id,
        issued_by=issued_by,
        notes=f"No-show: did not clock in for shift on {shift_date}.",
        late_minutes=-1,
        shift_date=shift_date,
    )
    return writeup_id, suspended


def auto_draft_noshow_writeups():
    """
    Called by the background thread every minute.
    For each shift whose start time + noshow_buffer_minutes has passed with no clock-in,
    creates a DRAFT no-show writeup (needs manager confirmation) if no record exists yet.
    Returns list of (full_name, shift_date) for any drafts created.
    """
    settings = get_writeup_settings()
    buffer   = settings.get("noshow_buffer_minutes", 10)
    results  = get_no_shows(buffer_minutes=buffer)
    drafted  = []
    for item in results:
        if not item["already_flagged"]:
            s = item["shift"]
            create_writeup(
                user_id=s["user_id"],
                issued_by=_system_user_id(),
                notes=f"No-show: did not clock in for shift on {s['day_date']}.",
                late_minutes=-1,
                shift_date=s["day_date"],
                status="draft",
            )
            drafted.append((s["full_name"], s["day_date"]))
    return drafted


#
# //Trusted Devices (hashed tokens, multi-device, revocable)//
#



def _hash_device_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode()).hexdigest()


def register_trusted_device(label: str, created_by: int) -> str:
    """Generate a new device token, store its hash, return the raw token (show once)."""
    raw = secrets.token_urlsafe(32)
    h   = _hash_device_token(raw)
    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO trusted_devices (label, token_hash, created_at, created_by) VALUES (?,?,?,?)",
            (label, h, now, created_by),
        )
        conn.commit()
    return raw


def get_trusted_devices() -> list:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM trusted_devices ORDER BY created_at DESC"
        ).fetchall()


def check_device_token(raw_token: str) -> bool:
    """Return True and update last_used_at if the token matches any registered device."""
    if not raw_token:
        return False
    h = _hash_device_token(raw_token)
    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id FROM trusted_devices WHERE token_hash=?", (h,)
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE trusted_devices SET last_used_at=? WHERE id=?",
                (now, row["id"]),
            )
            conn.commit()
            return True
    return False


def revoke_trusted_device(device_id: int) -> bool:
    with get_conn() as conn:
        n = conn.execute("DELETE FROM trusted_devices WHERE id=?", (device_id,)).rowcount
        conn.commit()
    return n > 0


def any_trusted_devices_registered() -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM trusted_devices").fetchone()
    return (row["n"] if row else 0) > 0


#
# //Leave Requests//
#

LEAVE_TYPES = ("vacation", "sick", "personal", "training", "unavailable")


def create_leave_request(user_id: int, request_type: str, date_from: str,
                         date_to: str, reason: str = "", link: str = "/time-off") -> int:
    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO leave_requests
               (user_id, request_type, date_from, date_to, reason, created_at)
               VALUES (?,?,?,?,?,?)""",
            (user_id, request_type, date_from, date_to, reason or "", now),
        )
        conn.commit()
        req_id = cur.lastrowid
    # //Notify managers//
    with get_conn() as conn:
        managers = conn.execute(
            "SELECT id FROM users WHERE role IN ('admin','manager') AND active=1"
        ).fetchall()
    user = get_user_by_id(user_id)
    name = user["full_name"] if user else "A staff member"
    for m in managers:
        create_notification(
            m["id"],
            f"{name} submitted a {request_type} request ({date_from} – {date_to}).",
            link=link,
        )
    return req_id


def get_leave_requests(user_id: int = None, status: str = None) -> list:
    with get_conn() as conn:
        q = """SELECT lr.*, u.full_name, u.username,
                      rv.full_name AS reviewer_name
               FROM leave_requests lr
               JOIN users u ON u.id = lr.user_id
               LEFT JOIN users rv ON rv.id = lr.reviewed_by
               WHERE 1=1"""
        params = []
        if user_id:
            q += " AND lr.user_id=?"
            params.append(user_id)
        if status:
            q += " AND lr.status=?"
            params.append(status)
        q += " ORDER BY lr.created_at DESC"
        return conn.execute(q, params).fetchall()


def _free_shifts_for_approved_leave(req):
    """
    Approved time off means the person is not working, so their shifts in the leave range that have not
    started yet become unassigned and a manager has to find cover. Shifts already started or finished are
    left alone (history, payroll, tips); no-show detection skips them instead (see get_no_shows).
    Pending swaps on a freed shift are closed. Returns the number of shifts freed.
    """
    now = datetime.now()
    today, now_t = now.date().isoformat(), now.strftime("%H:%M")
    swap_notices = []
    with get_conn() as conn:
        person = conn.execute("SELECT full_name FROM users WHERE id=?", (req["user_id"],)).fetchone()
        name = person["full_name"] if person else "Staff member"
        shifts = conn.execute(
            """SELECT id, notes FROM shifts
               WHERE user_id=? AND day_date BETWEEN ? AND ?
                 AND (day_date > ? OR (day_date = ? AND start_time > ?))""",
            (req["user_id"], req["date_from"], req["date_to"], today, today, now_t),
        ).fetchall()
        for s in shifts:
            note = f"Uncovered: {name} is on approved time off"
            new_notes = f"{s['notes']} · {note}" if s["notes"] else note
            conn.execute(
                "UPDATE shifts SET user_id=NULL, original_user_id=?, notes=? WHERE id=?",
                (req["user_id"], new_notes, s["id"]),
            )
            conn.execute("DELETE FROM shift_fair_tracking WHERE shift_id=?", (s["id"],))
            for sw in conn.execute(
                "SELECT id, requester_id, target_id FROM swap_requests "
                "WHERE status='pending' AND (shift_id=? OR target_shift_id=?)",
                (s["id"], s["id"]),
            ).fetchall():
                conn.execute("UPDATE swap_requests SET status='rejected' WHERE id=?", (sw["id"],))
                swap_notices += [sw["requester_id"], sw["target_id"]]
        conn.commit()
        managers = conn.execute(
            "SELECT id FROM users WHERE role IN ('admin','manager') AND active=1 AND id<>?",
            (req["user_id"],),
        ).fetchall()

    for uid in set(swap_notices):
        create_notification(
            uid,
            "A shift swap request was cancelled because the shift no longer has an owner (time off was approved).",
            link="/swaps",
        )
    if shifts:
        for m in managers:
            create_notification(
                m["id"],
                f"{name}'s time off was approved — {len(shifts)} upcoming shift(s) now need cover.",
                link="/schedule",
            )
    return len(shifts)


def review_leave_request(req_id: int, status: str, reviewed_by: int,
                         admin_notes: str = "", link: str = "/time-off"):
    """
    Approve or reject a pending request. Returns None if it cannot be reviewed (not found, already
    reviewed, or an invalid status), otherwise the number of shifts freed by an approval (0 for a rejection).
    """
    if status not in ("approved", "rejected"):
        return None
    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        req = conn.execute("SELECT * FROM leave_requests WHERE id=?", (req_id,)).fetchone()
        if not req or req["status"] != "pending":
            return None
        conn.execute(
            """UPDATE leave_requests
               SET status=?, reviewed_by=?, reviewed_at=?, admin_notes=?
               WHERE id=?""",
            (status, reviewed_by, now, admin_notes or "", req_id),
        )
        conn.commit()
    verb = "approved" if status == "approved" else "declined"
    create_notification(
        req["user_id"],
        f"Your {req['request_type']} request ({req['date_from']} – {req['date_to']}) was {verb}.",
        link=link,
    )
    return _free_shifts_for_approved_leave(req) if status == "approved" else 0


def count_pending_leave_requests() -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM leave_requests WHERE status='pending'"
        ).fetchone()
    return row["n"] if row else 0


#
# //Dashboard widget data//
#

def get_dashboard_manager_data(today_str: str, week_start: str, week_end: str) -> dict:
    """
    Returns all data needed for the manager dashboard widgets in one call.
    Keys: today_shifts, late_today, noshow_today, hours_this_week,
          payroll_this_week, pending_swap_count, pending_request_count
    """
    # //Today's shifts with basic info//
    with get_conn() as conn:
        today_shifts = conn.execute(
            """SELECT s.*, u.full_name
               FROM shifts s
               LEFT JOIN users u ON u.id = s.user_id
               WHERE s.day_date = ?
               ORDER BY s.start_time""",
            (today_str,),
        ).fetchall()

    # //Clock-in status for today//
    attendance = get_shift_attendance_status(today_str)

    late_today   = []
    noshow_today = []
    for s in today_shifts:
        att = attendance.get(s["id"])
        if att in ("late", "late_active"):
            late_today.append(s)
        elif att == "noshow":
            noshow_today.append(s)

    # //This-week totals//
    records_week = get_time_records(start_date=week_start, end_date=week_end)
    hours_this_week   = 0.0
    payroll_this_week = 0.0
    with get_conn() as conn:
        rate_rows = conn.execute("SELECT id, hourly_rate FROM users").fetchall()
    rates = {r["id"]: (r["hourly_rate"] or 0.0) for r in rate_rows}
    mult   = get_payroll_rules()["ot_multiplier"]
    ot_map = overtime_by_record(week_start, week_end)       # same calculation as the payroll CSV
    for r in records_week:
        if r["clock_out"]:
            h = calc_hours(r)
            ot = ot_map.get(r["id"], 0.0)
            hours_this_week += h
            rate = rates.get(r["user_id"], 0.0)
            payroll_this_week += (h - ot) * rate + ot * rate * mult

    pending_swap_count    = len(get_swap_requests(status="pending"))
    pending_request_count = count_pending_leave_requests()
    pending_claim_count   = count_pending_claims()

    return {
        "today_shifts":        list(today_shifts),
        "today_attendance":    attendance,
        "late_today":          late_today,
        "noshow_today":        noshow_today,
        "hours_this_week":     round(hours_this_week, 1),
        "payroll_this_week":   round(payroll_this_week, 2),
        "pending_claim_count": pending_claim_count,
        "pending_swap_count":  pending_swap_count,
        "pending_request_count": pending_request_count,
    }
