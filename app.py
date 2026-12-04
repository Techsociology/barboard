"""
app.py — All Flask routes for BarBoard
"""

import io
import csv
import os
import json
import hmac
import calendar
import secrets
import sys
import threading
import time as _time
import logging
from datetime import date, datetime, timedelta
from functools import wraps

# // Password recovery runs here, before Flask loads and before anything touches the database //
if __name__ == "__main__" and "--reset-password" in sys.argv:
    import cli
    sys.exit(cli.main(sys.argv[1:]))

from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, Response, jsonify, g, make_response,
)

from flask_wtf.csrf import CSRFProtect
from werkzeug.exceptions import HTTPException
# //ProxyFix import removed — not used since we don't run behind a reverse proxy.//
# //Re-add `from werkzeug.middleware.proxy_fix import ProxyFix` if you put nginx//
# //or Caddy in front of BarBoard later, and uncomment the app.wsgi_app line below.//

try:
    from flask_talisman import Talisman
    _talisman_available = True
except ImportError:
    _talisman_available = False

try:
    from flask_limiter import Limiter
    from flask_limiter.util import get_remote_address
    _limiter_available = True
except ImportError:
    _limiter_available = False

import database as db

#
# //App setup//
#

def _data_dir() -> str:
    """Writable folder for persistent files (DB, secret key, log) — see db.get_data_dir()."""
    return db.get_data_dir()


def resource_path(relative):
    """Locate bundled read-only resource (templates/static) for PyInstaller."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


app = Flask(
    __name__,
    template_folder=resource_path("templates"),
    static_folder=resource_path("static"),
)

def _get_or_create_secret_key() -> str:
    # //1. Explicit env var — server / CI deployments//
    env_key = os.environ.get("SECRET_KEY", "").strip()
    if env_key:
        return env_key
    # //2. Persist in the writable data dir so sessions survive restarts//
    key_path = os.path.join(_data_dir(), ".secret_key")
    try:
        if os.path.exists(key_path):
            stored = open(key_path).read().strip()
            if len(stored) >= 32:
                return stored
        new_key = secrets.token_hex(32)
        with open(key_path, "w") as f:
            f.write(new_key)
        return new_key
    except OSError:
        # //Not writable — ephemeral key (sessions die on restart)//
        return secrets.token_hex(32)


app.secret_key = _get_or_create_secret_key()

# //Basic error logging — writes to barboard.log next to the DB//
logging.basicConfig(
    filename=os.path.join(_data_dir(), "barboard.log"),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logging.info("Data folder: %s | database: %s", _data_dir(), db.DB_PATH)
if db.stray_db_warning():
    logging.warning(db.stray_db_warning())

#
# //Production / internet-facing security//
#

# //ProxyFix is only needed when running behind nginx/Caddy/etc.//
# //For direct Waitress serving on a LAN, it must be disabled — applying it//
# //with no real proxy causes header misreads that break sessions & CSRF.//
# //Re-enable this line only if you add a reverse proxy in front of BarBoard://
# app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# //Detect whether we're running behind HTTPS (set FORCE_HTTPS=1 in production)//
_FORCE_HTTPS = os.environ.get("FORCE_HTTPS", "0") == "1"

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=_FORCE_HTTPS,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    # //SSL_STRICT=False: LAN devices have a different Referer host than the server//
    WTF_CSRF_SSL_STRICT=False,
    # //24h token lifetime so long-open tabs don't expire//
    WTF_CSRF_TIME_LIMIT=86400,
)

# //Security headers via Flask-Talisman (HSTS, CSP, X-Frame-Options, …)//
if _talisman_available:
    _csp = {
        "default-src": "'self'",
        # //unsafe-inline is needed because the app uses inline <script> blocks;//
        # //tighten to nonces if you refactor templates later.//
        "script-src":  ["'self'", "'unsafe-inline'"],
        "style-src":   ["'self'", "'unsafe-inline'"],
        "img-src":     ["'self'", "data:"],
        "font-src":    "'self'",
        "connect-src": "'self'",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
    }
    Talisman(
        app,
        force_https=_FORCE_HTTPS,
        strict_transport_security=_FORCE_HTTPS,
        strict_transport_security_max_age=31_536_000,
        strict_transport_security_include_subdomains=True,
        content_security_policy=_csp,
        content_security_policy_nonce_in=None,
        referrer_policy="strict-origin-when-cross-origin",
        frame_options="DENY",
        # //CRITICAL: Talisman defaults session_cookie_secure=True and force-//
        # //overwrites app.config['SESSION_COOKIE_SECURE'] on every request,//
        # //regardless of what was set above. Over plain HTTP (LAN, no reverse//
        # //proxy/TLS) that makes the browser silently refuse to store/send the//
        # //session cookie at all -> no session -> "CSRF session token missing"//
        # //on every device except possibly the host itself. Must match _FORCE_HTTPS.//
        session_cookie_secure=_FORCE_HTTPS,
    )

# //Per-IP rate limiting — guards against brute-force and scraping//
if _limiter_available:
    limiter = Limiter(
        get_remote_address,
        app=app,
        default_limits=["300 per minute"],
        storage_uri="memory://",
    )
else:
    # //Stub so the @limiter.limit decorator below is still valid//
    class _StubLimiter:
        def limit(self, *a, **kw):
            return lambda f: f
        def exempt(self, f):
            return f
    limiter = _StubLimiter()

csrf = CSRFProtect(app)

db.init_db()

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# //Custom Jinja2 filters//
@app.template_filter("weekday")
def weekday_filter(date_str):
    """Return the day-of-week index (0=Mon) for an ISO date string."""
    try:
        return date.fromisoformat(date_str).weekday()
    except Exception:
        return 0
CERT_OPTIONS  = ["Bartender", "Barback", "Server", "Manager on Duty", "Security", "Busser", "Host"]
ROLE_LABELS   = ["Bartender", "Barback", "Server", "Manager on Duty", "Security", "Busser", "Host", "Opener", "Closer"]
MANAGER_ROLES = ("admin", "manager")   # roles with scheduling/management access

#
# //Auth decorators//
#

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        g.user = db.get_user_by_id(session["user_id"])
        if not g.user or not g.user["active"]:
            session.clear()
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login"))
            g.user = db.get_user_by_id(session["user_id"])
            if not g.user or g.user["role"] not in roles:
                flash("Access denied.", "error")
                return redirect(url_for("dashboard"))
            return f(*args, **kwargs)
        return decorated
    return decorator


# //First run: until the owner account exists, every page sends you to /setup//
_setup_done = False


@app.before_request
def require_setup():
    global _setup_done
    if _setup_done:
        return None
    if db.has_users():
        _setup_done = True
        return None
    if request.endpoint in ("setup", "static"):
        return None
    return redirect(url_for("setup"))


def _setup_allowed_here() -> bool:
    """Setup creates the owner, so only the computer running BarBoard may do it (the app listens on the LAN)."""
    if os.environ.get("ALLOW_REMOTE_SETUP", "").strip() == "1":
        return True
    return request.remote_addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


#
# //Audit log helpers (who did what — see /audit-log)//
#

def audit(action, summary, *, type=None, id=None, label=None, details=None):
    """Record an action by the logged-in user ('System' when nobody is logged in)."""
    u = g.get("user")
    db.log_audit(u["id"] if u else None, u["full_name"] if u else "System",
                 action, summary, type, id, label, details)


def _norm(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def _changes(before, after, fields):
    """{field: [old, new]} for the fields whose value really changed."""
    out = {}
    for f in fields:
        a, b = _norm(before.get(f)), _norm(after.get(f))
        if a != b:
            out[f] = [a, b]
    return out


def _changes_text(ch):
    return "; ".join(f"{k.replace('_', ' ')}: {o or '—'} → {n or '—'}" for k, (o, n) in ch.items())


def _uname(user_id):
    u = db.get_user_by_id(user_id) if user_id else None
    return u["full_name"] if u else "Unassigned"


def _shift_text(sh):
    return f"{sh['day_date']} {sh['start_time']}–{sh['end_time']} {sh['role_label'] or ''}".strip()


@app.route("/setup", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def setup():
    global _setup_done
    if db.has_users():
        _setup_done = True
        return redirect(url_for("login"))
    if not _setup_allowed_here():
        return render_template("setup.html", blocked=True, error=None, form={}), 403
    error = None
    form = {}
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username  = request.form.get("username", "").strip()
        password  = request.form.get("password", "")
        confirm   = request.form.get("confirm_password", "")
        form = {"full_name": full_name, "username": username}
        if not full_name or not username or not password:
            error = "Name, username and password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        elif password != confirm:
            error = "Passwords do not match."
        else:
            new_id = db.create_first_admin(username, password, full_name)
            if new_id is None:       # someone else finished setup first
                _setup_done = True
                return redirect(url_for("login"))
            _setup_done = True
            db.log_audit(new_id, full_name, "system.setup", f"First-run setup: owner account '{username}' created",
                         "user", new_id, full_name)
            session.clear()
            session.permanent = True
            session["user_id"] = new_id
            flash(f"Welcome to BarBoard, {full_name}! Your owner account is ready.", "success")
            return redirect(url_for("dashboard"))
    return render_template("setup.html", blocked=False, error=error, form=form)


@app.before_request
def load_user():
    g.user = db.get_user_by_id(session["user_id"]) if "user_id" in session else None
    # //Touch the session on EVERY request (not just GET) so the CSRF token is//
    # //always seeded and the session cookie is always sent back to the client.//
    # //This fixes "CSRF session token is missing" when a LAN device POSTs//
    # //without having first received a session cookie via a GET.//
    session.modified = True


#
# //Template globals//
#

@app.context_processor
def inject_globals():
    unread_notifications = 0
    if g.user:
        unread_notifications = db.count_unread_notifications(g.user["id"])
    pending_writeup_drafts = 0
    open_shifts_badge = 0          # managers: claims waiting for review; staff: open shifts they could take
    if g.user and g.user["role"] in MANAGER_ROLES:
        pending_writeup_drafts = db.count_writeup_drafts()
        open_shifts_badge = db.count_pending_claims()
    elif g.user:
        open_shifts_badge = db.count_claimable_open_shifts(g.user["id"])
    return dict(
        g_user=g.user,
        day_names=DAY_NAMES,
        today=date.today().isoformat(),
        min=min,
        max=max,
        enumerate=enumerate,
        unread_notifications=unread_notifications,
        pending_writeup_drafts=pending_writeup_drafts,
        open_shifts_badge=open_shifts_badge,
        MANAGER_ROLES=MANAGER_ROLES,
    )


#
# //Auth routes//
#

@app.route("/", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def login():
    if g.user:
        return redirect(url_for("dashboard"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = db.get_user_by_username(username)

        if user:
            # //Check lockout before testing the password//
            is_locked, unlock_at = db.get_account_lockout(user["id"])
            if is_locked:
                remaining = max(0, int((unlock_at - datetime.utcnow()).total_seconds() // 60)) + 1
                error = (
                    f"Account locked after too many failed attempts. "
                    f"Try again in ~{remaining} minute{'s' if remaining != 1 else ''}."
                )
            elif db.check_password(password, user["password"]):
                if not user["active"]:
                    error = "Account suspended. Contact an admin to unlock your account."
                else:
                    db.clear_login_failures(user["id"])
                    session.permanent = True          # honour PERMANENT_SESSION_LIFETIME
                    session["user_id"] = user["id"]
                    flash(f"Welcome back, {user['full_name']}!", "success")
                    if user["role"] == "admin" and username == "admin" and db.check_password("admin123", user["password"]):
                        flash(
                            "⚠ You are using the default admin credentials. "
                            "Please change your password immediately or create a new admin account and delete this one.",
                            "warning",
                        )
                    return redirect(url_for("dashboard"))
            else:
                attempt_count, _ = db.record_login_failure(user["id"])
                remaining_attempts = max(0, db._LOGIN_MAX_ATTEMPTS - attempt_count)
                if remaining_attempts > 0:
                    error = f"Invalid username or password. {remaining_attempts} attempt{'s' if remaining_attempts != 1 else ''} remaining."
                else:
                    error = f"Account locked for {db._LOGIN_LOCKOUT_MINS} minutes due to too many failed attempts."
        else:
            # //Username not found — generic message to avoid user enumeration//
            error = "Invalid username or password."

    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current = request.form.get("current_password", "")
        new_pw  = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        if not db.check_password(current, g.user["password"]):
            flash("Current password is incorrect.", "error")
        elif len(new_pw) < 6:
            flash("New password must be at least 6 characters.", "error")
        elif new_pw != confirm:
            flash("Passwords do not match.", "error")
        else:
            db.update_user_password(g.user["id"], new_pw)
            audit("user.password_change", f"{g.user['full_name']} changed their own password",
                  type="user", id=g.user["id"], label=g.user["full_name"])
            flash("Password updated successfully.", "success")
            return redirect(url_for("dashboard"))
    return render_template("change_password.html")


#
# //Dashboard//
#

@app.route("/dashboard")
@login_required
def dashboard():
    today      = date.today()
    today_str  = today.isoformat()
    week_start = db.get_week_start(today).isoformat()
    week_end   = (db.get_week_start(today) + timedelta(days=6)).isoformat()
    shifts     = db.get_shifts_for_week(week_start)

    open_record = db.get_open_record(g.user["id"])
    upcoming    = db.get_upcoming_shifts(g.user["id"], limit=6)
    my_shifts   = []
    my_swaps    = []
    my_requests = []

    if g.user["role"] == "staff":
        my_shifts   = db.get_shifts_for_user_week(g.user["id"], week_start)
        my_swaps    = db.get_swap_requests(user_id=g.user["id"])
        my_requests = db.get_leave_requests(user_id=g.user["id"])

    mgr_data = {}
    ot_flags = []
    if g.user["role"] in MANAGER_ROLES:
        mgr_data = db.get_dashboard_manager_data(today_str, week_start, week_end)
        ot_flags = db.get_overtime_flags(week_start)

    return render_template(
        "dashboard.html",
        week_start=week_start,
        shifts=shifts,
        open_record=open_record,
        my_shifts=my_shifts,
        upcoming=upcoming,
        my_swaps=my_swaps,
        my_requests=my_requests,
        mgr_data=mgr_data,
        ot_flags=ot_flags,
        today=today_str,
    )


#
# //Time Clock//
#

@app.route("/timeclock", methods=["GET", "POST"])
@login_required
def timeclock():
    open_record = db.get_open_record(g.user["id"])
    if request.method == "POST":
        action = request.form.get("action")
        if action == "clock_in":
            if open_record:
                flash("You are already clocked in.", "warning")
            else:
                # //Trusted device check (multi-device, hashed tokens)//
                if db.any_trusted_devices_registered():
                    device_cookie = request.cookies.get(DEVICE_COOKIE, "")
                    if not db.check_device_token(device_cookie):
                        flash("Clock-in is restricted to trusted devices. Ask an admin to register this device.", "error")
                        return redirect(url_for("timeclock"))
                user_pin = g.user["pin"] or ""
                entered_pin = request.form.get("pin", "").strip()
                if user_pin and not hmac.compare_digest(entered_pin, user_pin):
                    flash("Incorrect PIN. Please try again.", "error")
                    return redirect(url_for("timeclock"))
                db.clock_in(g.user["id"])
                flash("Clocked in successfully.", "success")
                # //Auto-check for lateness: creates a draft for a manager to review, not a writeup//
                late_mins, wu_id = db.check_and_draft_lateness_writeup(
                    g.user["id"], datetime.now()
                )
                if wu_id:
                    flash(
                        f"⚠ You were {late_mins} minute(s) late — this has been flagged for your manager to review.",
                        "warning",
                    )
        elif action == "clock_out":
            if not open_record:
                flash("You are not clocked in.", "warning")
            else:
                break_mins = int(request.form.get("break_mins", 0) or 0)
                notes = request.form.get("notes", "")
                db.clock_out(open_record["id"], break_mins, notes)
                flash("Clocked out successfully.", "success")
        return redirect(url_for("timeclock"))

    # //Show records for this user with date filtering//
    filter_start = request.args.get("from", (date.today() - timedelta(days=30)).isoformat())
    filter_end   = request.args.get("to", date.today().isoformat())
    records = db.get_time_records(user_id=g.user["id"], start_date=filter_start, end_date=filter_end)
    ot_map  = db.overtime_by_record(filter_start, filter_end, user_id=g.user["id"])
    records_with_hours = [
        (r,
         db.calc_hours(r) if r["clock_out"] else None,
         db.calc_punctuality(r),
         db.calc_clock_out_punctuality(r),
         ot_map.get(r["id"], 0.0))
        for r in records
    ]
    open_record = db.get_open_record(g.user["id"])
    return render_template(
        "timeclock.html",
        open_record=open_record,
        records=records_with_hours,
        filter_start=filter_start,
        filter_end=filter_end,
    )


@app.route("/timeclock/admin", methods=["GET"])
@role_required(*MANAGER_ROLES)
def timeclock_admin():
    start_date = request.args.get("start_date", (date.today() - timedelta(days=7)).isoformat())
    end_date   = request.args.get("end_date",   date.today().isoformat())
    user_id    = request.args.get("user_id", type=int)
    records    = db.get_time_records(user_id=user_id, start_date=start_date, end_date=end_date)
    ot_map     = db.overtime_by_record(start_date, end_date, user_id=user_id)
    records_with_hours = [
        (r,
         db.calc_hours(r) if r["clock_out"] else None,
         db.calc_punctuality(r),
         db.calc_clock_out_punctuality(r),
         ot_map.get(r["id"], 0.0))
        for r in records
    ]
    users      = db.get_all_users()
    clocked_in = db.get_clocked_in_user_ids()
    return render_template(
        "timeclock_admin.html",
        records=records_with_hours,
        users=users,
        start_date=start_date,
        end_date=end_date,
        sel_user=user_id,
        clocked_in=clocked_in,
        locked_through=db.get_locked_through(),
    )


def _blocked_by_lock(verb, rec):
    """Tell the user, and keep a trace that someone tried to change paid hours."""
    who = _uname(rec["user_id"])
    day = (rec["clock_in"] or "").replace("T", " ")[:10]
    lock = db.get_locked_through()
    flash(f"🔒 Payroll is locked through {lock}. Unlock it in Settings first if this really needs to change.", "error")
    audit("payroll.blocked", f"Blocked: tried to {verb} {who}'s time record #{rec['id']} ({day}) — payroll is locked through {lock}",
          type="time_record", id=rec["id"], label=f"{who} · {day}")


@app.route("/timeclock/edit/<int:record_id>", methods=["GET", "POST"])
@role_required(*MANAGER_ROLES)
def edit_time_record(record_id):
    with db.get_conn() as conn:
        record = conn.execute(
            "SELECT * FROM time_records WHERE id=?", (record_id,)
        ).fetchone()
    if not record:
        flash("Record not found.", "error")
        return redirect(url_for("timeclock_admin"))
    if db.is_date_locked(record["clock_in"]):
        _blocked_by_lock("edit", record)
        return redirect(url_for("timeclock_admin"))

    if request.method == "POST":
        clock_in  = request.form.get("clock_in")
        clock_out = request.form.get("clock_out") or None
        break_mins = int(request.form.get("break_mins", 0) or 0)
        notes = request.form.get("notes", "")
        if db.is_date_locked(clock_in):
            flash(f"🔒 Payroll is locked through {db.get_locked_through()}: a record can't be moved into that period.", "error")
            return redirect(url_for("edit_time_record", record_id=record_id))
        if not db.edit_time_record(record_id, clock_in, clock_out, break_mins, notes, g.user["id"]):
            flash("Could not save: check the start date and time.", "error")
            return redirect(url_for("edit_time_record", record_id=record_id))
        # //Log what really changed (the form uses 'T' and no seconds, the DB does not)//
        _t = lambda v: (v or "").replace("T", " ")[:16]
        ch = _changes(
            {"clock_in": _t(record["clock_in"]), "clock_out": _t(record["clock_out"]),
             "break_mins": record["break_mins"] or 0, "notes": record["notes"] or ""},
            {"clock_in": _t(clock_in), "clock_out": _t(clock_out),
             "break_mins": break_mins, "notes": notes},
            ("clock_in", "clock_out", "break_mins", "notes"))
        if ch:
            who = _uname(record["user_id"])
            audit("time_record.edit", f"Edited {who}'s time record #{record_id} ({_t(record['clock_in'])[:10]}): {_changes_text(ch)}",
                  type="time_record", id=record_id, label=f"{who} · {_t(record['clock_in'])[:10]}",
                  details={"changes": ch})
        flash("Time record updated.", "success")
        return redirect(url_for("timeclock_admin"))

    return render_template("edit_time_record.html", record=record)


@app.route("/timeclock/delete/<int:record_id>", methods=["POST"])
@role_required("admin")
def delete_time_record(record_id):
    with db.get_conn() as conn:
        rec = conn.execute("SELECT * FROM time_records WHERE id=?", (record_id,)).fetchone()
    if rec and db.is_date_locked(rec["clock_in"]):
        _blocked_by_lock("delete", rec)
        return redirect(url_for("timeclock_admin"))
    if not db.delete_time_record(record_id):
        rec = None
    if rec:
        who = _uname(rec["user_id"])
        audit("time_record.delete",
              f"Deleted {who}'s time record #{record_id}: {(rec['clock_in'] or '').replace('T', ' ')[:16]} → {(rec['clock_out'] or 'still open').replace('T', ' ')[:16]}",
              type="time_record", id=record_id, label=f"{who} · {(rec['clock_in'] or '')[:10]}",
              details={"snapshot": dict(rec)})
    flash("Record deleted.", "success")
    return redirect(url_for("timeclock_admin"))


#
# //Schedule Builder//
#

@app.route("/schedule")
@login_required
def schedule():

    # //Accept ?month=YYYY-MM, default to current month//
    month_str = request.args.get("month", date.today().strftime("%Y-%m"))
    try:
        year, month = map(int, month_str.split("-"))
    except ValueError:
        year, month  = date.today().year, date.today().month
    month_str = f"{year:04d}-{month:02d}"

    # //Month navigation//
    first_day     = date(year, month, 1)
    prev_month_dt = (first_day - timedelta(days=1))
    next_month_dt = (first_day + timedelta(days=calendar.monthrange(year, month)[1]))
    prev_month    = prev_month_dt.strftime("%Y-%m")
    next_month    = next_month_dt.strftime("%Y-%m")
    month_name    = calendar.month_name[month]

    # //All shifts in this month//
    shifts = db.get_shifts_for_month(year, month)
    shifts_by_date = {}
    for s in shifts:
        shifts_by_date.setdefault(s["day_date"], []).append(dict(s))

    # //Calendar weeks — list of [Mon..Sun] day numbers, 0 = outside month//
    weeks = calendar.monthcalendar(year, month)

    # //Coverage issues + overtime flags (check each week in the month)//
    coverage_issues = []
    overtime_flags  = {}   # week_start -> list of flag dicts
    if g.user["role"] in MANAGER_ROLES:
        seen_weeks = set()
        for week in weeks:
            for day_num in week:
                if day_num == 0:
                    continue
                ws = db.get_week_start(date(year, month, day_num)).isoformat()
                if ws not in seen_weeks:
                    seen_weeks.add(ws)
                    coverage_issues.extend(db.check_role_coverage(ws))
                    flags = db.get_overtime_flags(ws)
                    if flags:
                        overtime_flags[ws] = flags

    # //Availability map (day-of-week based, no month dependency)//
    avail_map = db.get_availability_map()

    # //Per-shift attendance status for today's pill colours//
    today_str        = date.today().isoformat()
    shift_attendance = db.get_shift_attendance_status(today_str)

    # //Past-shift worked status for the whole month (for colour coding)//
    month_first = date(year, month, 1).isoformat()
    month_last  = date(year, month, __import__('calendar').monthrange(year, month)[1]).isoformat()
    worked_shift_ids = db.get_worked_shift_ids(month_first, month_last)

    # //Staff filter (person view)//
    staff_filter = request.args.get("staff", type=int)
    all_users    = db.get_all_users()

    return render_template(
        "schedule.html",
        month_str=month_str,
        month_name=month_name,
        year=year,
        month=month,
        weeks=weeks,
        shifts_by_date=shifts_by_date,
        prev_month=prev_month,
        next_month=next_month,
        coverage_issues=coverage_issues,
        overtime_flags=overtime_flags,
        avail_map=avail_map,
        day_names=DAY_NAMES,
        role_labels=ROLE_LABELS,
        shift_attendance=shift_attendance,
        worked_shift_ids=worked_shift_ids,
        today=today_str,
        staff_filter=staff_filter,
        all_users=all_users,
    )


@app.route("/schedule/add", methods=["GET", "POST"])
@role_required(*MANAGER_ROLES)
def add_shift():
    week_start = request.args.get("week", db.get_week_start(date.today()).isoformat())
    day_date   = request.args.get("day", week_start)
    users      = db.get_all_users()
    user_certs = {u["id"]: db.get_user_certs(u["id"]) for u in users}

    if request.method == "POST":
        user_id    = request.form.get("user_id", type=int)
        day_date   = request.form.get("day_date")
        start_time = request.form.get("start_time")
        end_time   = request.form.get("end_time")
        role_label = request.form.get("role_label", "").strip()
        notes      = request.form.get("notes", "")
        week_start = db.get_week_start(date.fromisoformat(day_date)).isoformat()

        if not role_label:
            flash("Role / Position is required.", "error")
            return render_template("shift_form.html", action="add", month_str=day_date[:7],
                                   day_date=day_date, users=users, shift=None,
                                   role_labels=ROLE_LABELS, user_certs=user_certs)

        warnings = []
        if user_id and db.check_shift_overlap(user_id, day_date, start_time, end_time):
            warnings.append("⚠ Overlap detected: this employee already has a shift at this time.")

        weekly_hours = db.get_weekly_hours(user_id, week_start) if user_id else 0
        sh, sm = map(int, start_time.split(":"))
        eh, em = map(int, end_time.split(":"))
        new_h = ((eh * 60 + em) - (sh * 60 + sm)) / 60
        if new_h < 0:
            new_h += 24
        ot_limit = db.get_payroll_rules()["weekly_ot_hours"]
        if ot_limit > 0 and weekly_hours + new_h > ot_limit:
            warnings.append(f"⚠ Overtime warning: this brings weekly hours to {weekly_hours + new_h:.1f}h (>{ot_limit:g}h).")

        if user_id and db.on_approved_leave(user_id, day_date):
            warnings.append("⚠ Approved time off: this employee is on approved leave that day.")

        new_id = db.create_shift(user_id, week_start, day_date, start_time, end_time, role_label, notes, g.user["id"])
        _new = {"day_date": day_date, "start_time": start_time, "end_time": end_time, "role_label": role_label}
        audit("shift.create", f"Added shift #{new_id} ({_shift_text(_new)}) for {_uname(user_id)}"
                              + (" — with warnings" if warnings else ""),
              type="shift", id=new_id, label=_shift_text(_new),
              details={"snapshot": {"assigned_to": _uname(user_id), "date": day_date, "start": start_time,
                                    "end": end_time, "role": role_label, "notes": notes},
                       **({"warnings": [w.lstrip("⚠ ") for w in warnings]} if warnings else {})})
        for w in warnings:
            flash(w, "warning")
        flash("Shift created.", "success")
        return redirect(url_for("schedule", month=day_date[:7]))

    avail_data = db.get_all_users_availability()
    return render_template(
        "shift_form.html",
        action="add",
        month_str=day_date[:7],
        day_date=day_date,
        users=users,
        shift=None,
        role_labels=ROLE_LABELS,
        user_certs=user_certs,
        avail_data=avail_data,
        leave_data=db.get_approved_leave_map(),
    )


@app.route("/schedule/edit/<int:shift_id>", methods=["GET", "POST"])
@role_required(*MANAGER_ROLES)
def edit_shift(shift_id):
    shift = db.get_shift_by_id(shift_id)
    if not shift:
        flash("Shift not found.", "error")
        return redirect(url_for("schedule"))
    users      = db.get_all_users()
    user_certs = {u["id"]: db.get_user_certs(u["id"]) for u in users}

    if request.method == "POST":
        user_id    = request.form.get("user_id", type=int)
        day_date   = request.form.get("day_date")
        start_time = request.form.get("start_time")
        end_time   = request.form.get("end_time")
        role_label = request.form.get("role_label", "").strip()
        notes      = request.form.get("notes", "")

        if not role_label:
            flash("Role / Position is required.", "error")
            return render_template("shift_form.html", action="edit", month_str=shift["day_date"][:7],
                                   day_date=shift["day_date"], users=users, shift=dict(shift),
                                   role_labels=ROLE_LABELS, user_certs=user_certs)

        if user_id and db.check_shift_overlap(user_id, day_date, start_time, end_time, exclude_id=shift_id):
            flash("⚠ Overlap detected: this employee already has a shift at this time.", "warning")
        if user_id and db.on_approved_leave(user_id, day_date):
            flash("⚠ Approved time off: this employee is on approved leave that day.", "warning")

        db.update_shift(shift_id, user_id, day_date, start_time, end_time, role_label, notes)
        ch = _changes(
            {"assigned_to": _uname(shift["user_id"]), "date": shift["day_date"], "start": shift["start_time"],
             "end": shift["end_time"], "role": shift["role_label"], "notes": shift["notes"]},
            {"assigned_to": _uname(user_id), "date": day_date, "start": start_time,
             "end": end_time, "role": role_label, "notes": notes},
            ("assigned_to", "date", "start", "end", "role", "notes"))
        if ch:
            audit("shift.edit", f"Edited shift #{shift_id} ({_shift_text(shift)}): {_changes_text(ch)}",
                  type="shift", id=shift_id, label=_shift_text(shift), details={"changes": ch})
        flash("Shift updated.", "success")
        return redirect(url_for("schedule", month=day_date[:7]))

    avail_data = db.get_all_users_availability()
    return render_template(
        "shift_form.html",
        action="edit",
        month_str=shift["day_date"][:7],
        day_date=shift["day_date"],
        users=users,
        shift=dict(shift),
        role_labels=ROLE_LABELS,
        user_certs=user_certs,
        avail_data=avail_data,
        leave_data=db.get_approved_leave_map(),
    )


@app.route("/schedule/delete/<int:shift_id>", methods=["POST"])
@role_required(*MANAGER_ROLES)
def delete_shift(shift_id):
    shift = db.get_shift_by_id(shift_id)
    month = shift["day_date"][:7] if shift else date.today().strftime("%Y-%m")
    db.delete_shift(shift_id)
    if shift:
        audit("shift.delete", f"Deleted shift #{shift_id}: {_shift_text(shift)} ({_uname(shift['user_id'])})",
              type="shift", id=shift_id, label=_shift_text(shift), details={"snapshot": dict(shift)})
    flash("Shift deleted.", "success")
    return redirect(url_for("schedule", month=month))


#
# //Templates//
#

@app.route("/templates")
@role_required(*MANAGER_ROLES)
def templates():
    tmpl_list = db.get_all_templates()
    return render_template("templates.html", templates=tmpl_list)


@app.route("/templates/new", methods=["GET", "POST"])
@role_required(*MANAGER_ROLES)
def new_template():
    # //Templates no longer need a name/description up front — create one//
    # //immediately with a placeholder name and drop straight into the slot//
    # //configuration screen, where slots can be added right away.//
    tid = db.create_template(
        f"Template {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}-{secrets.token_hex(3)}",
        "", g.user["id"],
    )
    return redirect(url_for("edit_template", template_id=tid))


@app.route("/templates/<int:template_id>", methods=["GET", "POST"])
@role_required(*MANAGER_ROLES)
def edit_template(template_id):
    tmpl = db.get_template_by_id(template_id)
    if not tmpl:
        flash("Template not found.", "error")
        return redirect(url_for("templates"))

    if request.method == "POST":
        action = request.form.get("action")
        if action == "add_slot":
            db.add_template_slot(
                template_id,
                int(request.form.get("day_of_week")),
                request.form.get("start_time"),
                request.form.get("end_time"),
                request.form.get("user_id", type=int) or None,
                request.form.get("role_label", ""),
            )
            flash("Slot added.", "success")
        elif action == "delete_slot":
            db.delete_template_slot(int(request.form.get("slot_id")))
            flash("Slot removed.", "success")
        elif action == "apply":
            month_str = request.form.get("month")
            if not month_str:
                flash("Please select a month.", "error")
            else:
                try:
                    year, month = map(int, month_str.split("-"))
                except ValueError:
                    flash("Invalid month.", "error")
                    return redirect(url_for("edit_template", template_id=template_id))
                ids, skipped = db.apply_template_to_month(template_id, year, month, g.user["id"])
                if ids or skipped:
                    audit("shift.template", f"Applied template '{tmpl['name']}' to {month_str}: "
                                            f"{len(ids)} shift(s) created, {skipped} skipped (already existed)",
                          type="template", id=template_id, label=tmpl["name"],
                          details={"month": month_str, "created": len(ids), "skipped": skipped, "shift_ids": ids})
                msg = f"Created {len(ids)} shift(s) for {month_str}."
                if skipped:
                    msg += f" Skipped {skipped} slot(s) that already had a matching shift."
                flash(msg, "success")
                return redirect(url_for("schedule", month=month_str))
        return redirect(url_for("edit_template", template_id=template_id))

    slots  = db.get_template_slots(template_id)
    users  = db.get_all_users()
    return render_template(
        "template_form.html",
        template=dict(tmpl),
        slots=slots,
        staff=users,
        day_names=DAY_NAMES,
        role_labels=ROLE_LABELS,
        user_certs={u["id"]: db.get_user_certs(u["id"]) for u in users},
        default_month=date.today().strftime("%Y-%m"),
    )


@app.route("/templates/<int:template_id>/delete", methods=["POST"])
@role_required("admin")
def delete_template(template_id):
    db.delete_template(template_id)
    flash("Template deleted.", "success")
    return redirect(url_for("templates"))


#
# //Availability//
#

@app.route("/availability", methods=["GET", "POST"])
@login_required
def availability():
    if request.method == "POST":
        for dow in range(7):
            avail    = 1 if request.form.get(f"avail_{dow}") else 0
            pstart   = request.form.get(f"pstart_{dow}", "")
            pend     = request.form.get(f"pend_{dow}", "")
            note     = request.form.get(f"note_{dow}", "")
            db.upsert_availability(g.user["id"], dow, avail, pstart, pend, note)
        flash("Availability saved.", "success")
        return redirect(url_for("availability"))

    avail_rows = db.get_user_availability(g.user["id"])
    avail_map  = {r["day_of_week"]: dict(r) for r in avail_rows}
    return render_template("availability.html", avail_map=avail_map, day_names=DAY_NAMES)


#
# //Swap Requests//
#

@app.route("/swaps")
@login_required
def swaps():
    if g.user["role"] in MANAGER_ROLES:
        my_swaps = db.get_swap_requests()
    else:
        my_swaps = db.get_swap_requests(user_id=g.user["id"])
    return render_template("swaps.html", swaps=my_swaps)


@app.route("/swaps/new", methods=["GET", "POST"])
@login_required
def new_swap():
    # //Staff can only request swaps for their own shifts//
    today = date.today()
    week_start = db.get_week_start(today).isoformat()
    my_shifts = db.get_shifts_for_user_week(g.user["id"], week_start)
    # //Also fetch next week//
    next_week = (date.fromisoformat(week_start) + timedelta(days=7)).isoformat()
    my_shifts = list(my_shifts) + list(db.get_shifts_for_user_week(g.user["id"], next_week))
    users = [u for u in db.get_all_users() if u["id"] != g.user["id"]]

    if request.method == "POST":
        shift_id        = request.form.get("shift_id", type=int)
        target_id       = request.form.get("target_id", type=int)
        target_shift_id = request.form.get("target_shift_id", type=int) or None
        reason          = request.form.get("reason", "")

        if not shift_id or not target_id:
            flash("Please select a shift and a target staff member.", "error")
        else:
            # //Warn if the target already has a shift overlapping the one being swapped//
            my_shift = db.get_shift_by_id(shift_id)
            if my_shift and db.check_shift_overlap(
                target_id, my_shift["day_date"], my_shift["start_time"], my_shift["end_time"]
            ):
                flash(
                    "⚠ Warning: the selected staff member already has a shift that overlaps the one you want to swap. "
                    "The request will still be submitted, but an admin may reject it.",
                    "warning",
                )
            db.create_swap_request(g.user["id"], target_id, shift_id, target_shift_id, reason)
            flash("Swap request submitted.", "success")
            return redirect(url_for("swaps"))

    target_id = request.args.get("target_id", type=int)
    target_shifts = []
    if target_id:
        target_shifts = list(db.get_shifts_for_user_week(target_id, week_start)) + \
                        list(db.get_shifts_for_user_week(target_id, next_week))

    return render_template(
        "swap_form.html",
        my_shifts=my_shifts,
        users=users,
        target_id=target_id,
        target_shifts=target_shifts,
    )


@app.route("/swaps/<int:swap_id>/target-respond", methods=["POST"])
@login_required
def target_respond_swap(swap_id):
    """Target employee accepts or rejects a swap request directed at them."""
    accepted = request.form.get("response") == "accept"
    ok = db.respond_swap_as_target(swap_id, g.user["id"], accepted)
    if ok:
        flash(
            "Swap accepted — waiting for admin approval." if accepted else "Swap declined.",
            "success" if accepted else "info",
        )
    else:
        flash("Swap not found or already responded.", "error")
    return redirect(url_for("swaps"))


@app.route("/swaps/<int:swap_id>/review", methods=["POST"])
@role_required(*MANAGER_ROLES)
def review_swap(swap_id):
    status = request.form.get("status")
    # //Enforce two-stage: admin can only act after target has accepted//
    with db.get_conn() as conn:
        swap = conn.execute("SELECT * FROM swap_requests WHERE id=?", (swap_id,)).fetchone()
    if swap and swap["target_status"] != "accepted":
        flash("Waiting for the target employee to accept this swap first.", "warning")
        return redirect(url_for("swaps"))
    db.review_swap_request(swap_id, status, g.user["id"])
    if swap:
        audit("swap.review", f"{(status or '').title()} swap request #{swap_id}: {_uname(swap['requester_id'])} ↔ {_uname(swap['target_id'])}",
              type="swap", id=swap_id, label=f"{_uname(swap['requester_id'])} ↔ {_uname(swap['target_id'])}",
              details={"status": status})
    flash(f"Swap request {status}.", "success")
    return redirect(url_for("swaps"))


#
# //Open shifts: staff claim, manager approves//
#

@app.route("/open-shifts")
@login_required
def open_shifts():
    is_mgr = g.user["role"] in MANAGER_ROLES
    shifts = db.get_open_shifts()
    mine   = db.get_claims_for_user(g.user["id"])
    rows = []
    for sh in shifts:
        rows.append({
            "shift": sh,
            "dow": date.fromisoformat(sh["day_date"]).strftime("%a"),
            "notes": (sh["notes"] or "") if is_mgr else db.strip_uncovered_note(sh["notes"]),
            "my_claim": mine.get(sh["id"]),             # (status, claim_id) or None
            "blocker": db.claim_blocker(g.user["id"], sh),
        })
    claims = []
    if is_mgr:
        by_id = {sh["id"]: sh for sh in shifts}
        for c in db.get_pending_claims():
            sh = by_id.get(c["shift_id"]) or db.get_shift_by_id(c["shift_id"])
            claims.append({
                "claim": c, "shift": sh,
                "dow": date.fromisoformat(sh["day_date"]).strftime("%a"),
                "info": db.claim_review_info(sh, c["user_id"]),
                "blocker": db.claim_blocker(c["user_id"], sh),     # can it still be approved?
            })
    declined = db.get_declined_claims() if is_mgr else []
    return render_template("open_shifts.html", rows=rows, claims=claims, declined=declined, is_mgr=is_mgr)


@app.route("/open-shifts/<int:shift_id>/claim", methods=["POST"])
@login_required
def claim_open_shift(shift_id):
    claim_id, why = db.create_shift_claim(shift_id, g.user["id"])
    if why:
        flash(why, "warning")
    else:
        flash("Claim sent. A manager will review it.", "success")
    return redirect(url_for("open_shifts"))


@app.route("/open-shifts/claims/<int:claim_id>/withdraw", methods=["POST"])
@login_required
def withdraw_open_shift_claim(claim_id):
    if db.withdraw_shift_claim(claim_id, g.user["id"]):
        flash("Claim withdrawn.", "success")
    else:
        flash("That claim can no longer be withdrawn.", "warning")
    return redirect(url_for("open_shifts"))


def _audit_claim(verb, claim_id):
    with db.get_conn() as conn:
        c = conn.execute("SELECT * FROM shift_claims WHERE id=?", (claim_id,)).fetchone()
    sh = db.get_shift_by_id(c["shift_id"]) if c else None
    if not (c and sh):
        return
    who = _uname(c["user_id"])
    past = {"approve": "Approved", "reject": "Declined", "reconsider": "Reopened"}[verb]
    audit(f"claim.{verb}", f"{past} {who}'s claim for the shift {_shift_text(sh)}",
          type="claim", id=claim_id, label=f"{who} → {_shift_text(sh)}")


@app.route("/open-shifts/claims/<int:claim_id>/approve", methods=["POST"])
@role_required(*MANAGER_ROLES)
def approve_open_shift_claim(claim_id):
    ok, msg = db.approve_shift_claim(claim_id, g.user["id"])
    if ok:
        _audit_claim("approve", claim_id)
    flash(msg, "success" if ok else "warning")
    return redirect(url_for("open_shifts"))


@app.route("/open-shifts/claims/<int:claim_id>/reconsider", methods=["POST"])
@role_required(*MANAGER_ROLES)
def reconsider_open_shift_claim(claim_id):
    ok, msg = db.reconsider_shift_claim(claim_id, g.user["id"])
    if ok:
        _audit_claim("reconsider", claim_id)
    flash(msg, "success" if ok else "warning")
    return redirect(url_for("open_shifts"))


@app.route("/open-shifts/claims/<int:claim_id>/reject", methods=["POST"])
@role_required(*MANAGER_ROLES)
def reject_open_shift_claim(claim_id):
    if db.reject_shift_claim(claim_id, g.user["id"]):
        _audit_claim("reject", claim_id)
        flash("Claim declined.", "success")
    else:
        flash("That claim was already handled.", "warning")
    return redirect(url_for("open_shifts"))


#
# //Users / Staff Management//
#

@app.route("/users")
@role_required("admin")
def users():
    all_users = db.get_all_users(active_only=False)
    certs_map = db.get_all_certs_map()
    writeup_counts = {u["id"]: db.count_writeups(u["id"]) for u in all_users}
    return render_template("users.html", users=all_users, certs_map=certs_map, writeup_counts=writeup_counts)


@app.route("/users/new", methods=["GET", "POST"])
@role_required("admin")
def new_user():
    if request.method == "POST":
        username  = request.form.get("username", "").strip()
        password  = request.form.get("password", "")
        full_name = request.form.get("full_name", "").strip()
        role      = request.form.get("role", "staff")
        email     = request.form.get("email", "")
        phone     = request.form.get("phone", "")
        pin       = request.form.get("pin", "")
        certs     = request.form.getlist("certs")

        try:
            hourly_rate = float(request.form.get("hourly_rate", 0) or 0)
        except ValueError:
            hourly_rate = 0.0
        if not username or not password or not full_name:
            flash("Username, password, and full name are required.", "error")
        elif db.get_user_by_username(username):
            flash("Username already exists.", "error")
        else:
            db.create_user(username, password, full_name, role, email, phone, pin, hourly_rate)
            new_u = db.get_user_by_username(username)
            db.set_user_certs(new_u["id"], certs)
            audit("user.create", f"Created account '{username}' ({full_name}), role {role}",
                  type="user", id=new_u["id"], label=full_name,
                  details={"role": role, "hourly_rate": hourly_rate, "certs": certs})
            flash(f"User '{full_name}' created.", "success")
            return redirect(url_for("users"))

    return render_template("user_form.html", user=None, user_certs=[], cert_options=CERT_OPTIONS)


@app.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@role_required("admin")
def edit_user(user_id):
    user = db.get_user_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("users"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        role      = request.form.get("role", "staff")
        email     = request.form.get("email", "")
        phone     = request.form.get("phone", "")
        pin       = request.form.get("pin", "")
        active    = 1 if request.form.get("active") else 0

        # //Prevent disabling the last admin account//
        if user["role"] == "admin" and active == 0 and db.count_admins() <= 1:
            flash(
                "Cannot deactivate — this is the only active admin account. "
                "Promote another user to Admin first.",
                "error",
            )
            user_certs = db.get_user_certs(user_id)
            return render_template(
                "user_form.html",
                user=dict(user),
                user_certs=user_certs,
                cert_options=CERT_OPTIONS,
                is_last_admin=True,
            )
        certs     = request.form.getlist("certs")
        try:
            hourly_rate = float(request.form.get("hourly_rate", 0) or 0)
        except ValueError:
            hourly_rate = 0.0

        # //Prevent stranding the system with no admin//
        if user["role"] == "admin" and role != "admin" and db.count_admins() <= 1:
            flash(
                "Cannot change role — this is the only active admin account. "
                "Promote another user to Admin first.",
                "error",
            )
            user_certs = db.get_user_certs(user_id)
            return render_template(
                "user_form.html",
                user=dict(user),
                user_certs=user_certs,
                cert_options=CERT_OPTIONS,
                is_last_admin=True,
            )

        if not db.update_user(user_id, full_name, role, email, phone, pin, active, hourly_rate):
            flash("Cannot change this account — it is the only active admin.", "error")
            return redirect(url_for("users"))
        old_certs = sorted(db.get_user_certs(user_id))
        db.set_user_certs(user_id, certs)
        ch = _changes(
            {"name": user["full_name"], "role": user["role"], "email": user["email"], "phone": user["phone"],
             "hourly_rate": float(user["hourly_rate"] or 0), "active": user["active"],
             "certifications": ", ".join(old_certs)},
            {"name": full_name, "role": role, "email": email, "phone": phone,
             "hourly_rate": hourly_rate, "active": active, "certifications": ", ".join(sorted(certs))},
            ("name", "role", "email", "phone", "hourly_rate", "active", "certifications"))
        if _norm(user["pin"]) != _norm(pin):
            ch["pin"] = ["(hidden)", "changed"]       # //never write the PIN itself to the log//
        if ch:
            audit("user.edit", f"Edited {user['full_name']}'s account: {_changes_text(ch)}",
                  type="user", id=user_id, label=user["full_name"], details={"changes": ch})
        flash("User updated.", "success")
        return redirect(url_for("users"))

    # //Pass is_last_admin so the template can lock the role field//
    is_last_admin = (user["role"] == "admin" and db.count_admins() <= 1)
    user_certs = db.get_user_certs(user_id)
    return render_template(
        "user_form.html",
        user=dict(user),
        user_certs=user_certs,
        cert_options=CERT_OPTIONS,
        is_last_admin=is_last_admin,
    )


@app.route("/users/<int:user_id>/deactivate", methods=["POST"])
@role_required("admin")
def deactivate_user(user_id):
    if user_id == g.user["id"]:
        flash("You cannot deactivate your own account.", "error")
        return redirect(url_for("users"))
    user = db.get_user_by_id(user_id)
    if user and user["role"] == "admin" and db.count_admins() <= 1:
        flash(
            "Cannot deactivate — this is the only active admin account. "
            "Promote another user to Admin first.",
            "error",
        )
        return redirect(url_for("users"))
    if not db.deactivate_user(user_id):
        flash("Cannot deactivate — this is the only active admin account.", "error")
        return redirect(url_for("users"))
    audit("user.deactivate", f"Deactivated {user['full_name']}'s account",
          type="user", id=user_id, label=user["full_name"])
    flash(f"{user['full_name']} has been deactivated. Their shift history is preserved.", "success")
    return redirect(url_for("users"))


@app.route("/users/<int:user_id>/delete", methods=["POST"])
@role_required("admin")
def delete_user(user_id):
    """Permanent hard-delete. All history (shifts, writeups) loses the name association."""
    if user_id == g.user["id"]:
        flash("You cannot delete your own account.", "error")
    else:
        user = db.get_user_by_id(user_id)
        name = user["full_name"] if user else "User"
        if not user:
            flash("User not found.", "error")
        elif db.user_has_locked_records(user_id):
            flash(f"{name} has time records in a locked pay period, and deleting the account would erase them. "
                  "Deactivate the account instead (their history is kept).", "error")
            audit("payroll.blocked", f"Blocked: tried to delete {name}'s account — it has time records in the locked pay period",
                  type="user", id=user_id, label=name)
        elif db.delete_user(user_id):
            audit("user.delete", f"Permanently deleted {name}'s account ({user['username']}, {user['role']})",
                  type="user", id=user_id, label=name,
                  details={"snapshot": {"username": user["username"], "full_name": name, "role": user["role"],
                                        "hourly_rate": user["hourly_rate"]}})
            flash(f"{name} permanently deleted.", "success")
        else:
            flash("Cannot delete — this is the only active admin account.", "error")
    return redirect(url_for("users"))


@app.route("/profile")
@login_required
def profile():
    certs        = db.get_user_certs(g.user["id"])
    fair_stats   = db.get_fair_schedule_stats()
    my_stats     = fair_stats.get(g.user["id"], {})
    my_swaps     = db.get_swap_requests(user_id=g.user["id"])
    my_writeups  = db.get_writeups(user_id=g.user["id"], page=1, per_page=10)
    return render_template(
        "profile.html",
        certs=certs,
        my_stats=my_stats,
        my_swaps=my_swaps,
        my_writeups=my_writeups,
    )


#
# //Tip Pool//
#

@app.route("/tips")
@login_required
def tips():
    tip_records = db.get_tip_records()
    return render_template("tips.html", tip_records=tip_records)


@app.route("/tips/new", methods=["GET", "POST"])
@role_required(*MANAGER_ROLES)
def new_tip():
    users = db.get_all_users()
    if request.method == "POST":
        tip_date = request.form.get("tip_date")
        try:
            total_tips = float(request.form.get("total_tips", 0) or 0)
        except ValueError:
            flash("Total tips must be a number.", "error")
            return render_template("tip_form.html", users=users, today=date.today().isoformat())
        distributions = []
        for u in users:
            hours_key = f"hours_{u['id']}"
            try:
                hours = float(request.form.get(hours_key, 0) or 0)
            except ValueError:
                flash(f"Invalid hours value for {u['full_name']}.", "error")
                return render_template("tip_form.html", users=users, today=date.today().isoformat())
            if hours > 0:
                distributions.append({"user_id": u["id"], "hours": hours})
        if not distributions:
            flash("Please enter hours for at least one employee.", "error")
        elif total_tips <= 0:
            flash("Total tips must be greater than zero.", "error")
        else:
            note = request.form.get("note", "").strip()
            db.create_tip_record(tip_date, total_tips, distributions, g.user["id"], note=note)
            flash("Tip distribution recorded.", "success")
            return redirect(url_for("tips"))
    today = date.today().isoformat()
    return render_template("tip_form.html", users=users, today=today)


@app.route("/tips/<int:tip_id>")
@login_required
def tip_detail(tip_id):
    tip_records = db.get_tip_records()
    tip = next((t for t in tip_records if t["id"] == tip_id), None)
    if not tip:
        flash("Tip record not found.", "error")
        return redirect(url_for("tips"))
    distributions = db.get_tip_distributions(tip_id)
    audit_log = db.get_tip_audit_log(tip_id)
    return render_template("tip_detail.html", tip=tip, distributions=distributions, audit_log=audit_log)


@app.route("/tips/<int:tip_id>/edit", methods=["GET", "POST"])
@role_required(*MANAGER_ROLES)
def edit_tip(tip_id):
    tip_records = db.get_tip_records()
    tip = next((t for t in tip_records if t["id"] == tip_id), None)
    if not tip:
        flash("Tip record not found.", "error")
        return redirect(url_for("tips"))
    users = db.get_all_users()
    existing_dist = {d["user_id"]: d for d in db.get_tip_distributions(tip_id)}

    if request.method == "POST":
        tip_date = request.form.get("tip_date")
        try:
            total_tips = float(request.form.get("total_tips", 0) or 0)
        except ValueError:
            flash("Total tips must be a number.", "error")
            return render_template("tip_form.html", users=users, today=tip["tip_date"],
                                   edit_mode=True, tip=tip, existing_dist=existing_dist)
        distributions = []
        for u in users:
            hours_key = f"hours_{u['id']}"
            try:
                hours = float(request.form.get(hours_key, 0) or 0)
            except ValueError:
                flash(f"Invalid hours value for {u['full_name']}.", "error")
                return render_template("tip_form.html", users=users, today=tip["tip_date"],
                                       edit_mode=True, tip=tip, existing_dist=existing_dist)
            if hours > 0:
                distributions.append({"user_id": u["id"], "hours": hours})
        if not distributions:
            flash("Please enter hours for at least one employee.", "error")
        elif total_tips <= 0:
            flash("Total tips must be greater than zero.", "error")
        else:
            note = request.form.get("note", "").strip()
            db.update_tip_record(
                tip_id, tip_date, total_tips, distributions,
                actor_id=g.user["id"], actor_name=g.user["full_name"], note=note,
            )
            flash("Tip distribution updated.", "success")
            return redirect(url_for("tip_detail", tip_id=tip_id))

    return render_template("tip_form.html", users=users, today=tip["tip_date"],
                           edit_mode=True, tip=tip, existing_dist=existing_dist)


@app.route("/tips/<int:tip_id>/delete", methods=["POST"])
@role_required(*MANAGER_ROLES)
def delete_tip(tip_id):
    db.delete_tip_record(tip_id, actor_id=g.user["id"], actor_name=g.user["full_name"])
    flash("Tip record deleted.", "success")
    return redirect(url_for("tips"))


@app.route("/tips/audit")
@role_required(*MANAGER_ROLES)
def tip_audit():
    log = db.get_tip_audit_log()
    return render_template("tip_audit.html", log=log)


#
#
# //Reports & Exports//
#

@app.route("/reports")
@role_required(*MANAGER_ROLES)
def reports():
    fair_stats        = db.get_fair_schedule_stats()
    today             = date.today()
    pay_period_start  = today.replace(day=1).isoformat()   # first of current month
    return render_template(
        "reports.html",
        fair_stats=fair_stats,
        today=today.isoformat(),
        pay_period_start=pay_period_start,
    )


@app.route("/reports/schedule-pdf")
@role_required(*MANAGER_ROLES)
def schedule_pdf():
    """
    Renders a print-friendly monthly schedule page. Uses the browser's native
    print-to-PDF instead of a server-side PDF library, so there is no extra
    dependency to install and nothing that can go missing on the user's machine.
    """

    month_str = request.args.get("month", date.today().strftime("%Y-%m"))
    try:
        year, month = map(int, month_str.split("-"))
    except ValueError:
        year, month = date.today().year, date.today().month

    month_name = calendar.month_name[month]
    first_day  = date(year, month, 1)
    last_day   = date(year, month, calendar.monthrange(year, month)[1])

    with db.get_conn() as conn:
        rows = conn.execute(
            """SELECT s.*, u.full_name
               FROM shifts s
               LEFT JOIN users u ON u.id = s.user_id
               WHERE s.day_date >= ? AND s.day_date <= ?
               ORDER BY s.day_date, s.start_time""",
            (first_day.isoformat(), last_day.isoformat()),
        ).fetchall()

    shifts_by_date = {}
    for r in rows:
        shifts_by_date.setdefault(r["day_date"], []).append(dict(r))

    weeks = calendar.monthcalendar(year, month)

    return render_template(
        "schedule_print.html",
        year=year,
        month=month,
        month_name=month_name,
        weeks=weeks,
        shifts_by_date=shifts_by_date,
    )


@app.route("/reports/timeclock-csv")
@role_required(*MANAGER_ROLES)
def timeclock_csv():
    start_date = request.args.get("start_date", (date.today() - timedelta(days=30)).isoformat())
    end_date   = request.args.get("end_date", date.today().isoformat())
    records    = db.get_time_records(start_date=start_date, end_date=end_date)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Employee", "Username", "Clock In", "Clock Out", "Break (min)", "Hours Worked", "Notes"])
    for r in records:
        hours = db.calc_hours(r) if r["clock_out"] else ""
        writer.writerow([
            r["id"], _csv_safe(r["full_name"]), _csv_safe(r["username"]),
            r["clock_in"], r["clock_out"] or "",
            r["break_mins"], f"{hours:.2f}" if hours != "" else "",
            _csv_safe(r["notes"]),   # // staff type this at clock-out: must never run as a formula //
        ])

    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="timeclock_{start_date}_{end_date}.csv"'},
    )


@app.route("/reports/payroll-csv")
@role_required(*MANAGER_ROLES)
def payroll_csv():
    start_date = request.args.get("start_date", (date.today() - timedelta(days=14)).isoformat())
    end_date   = request.args.get("end_date", date.today().isoformat())
    summary    = db.get_payroll_summary(start_date, end_date)

    output = io.StringIO()
    writer = csv.writer(output)
    rules = db.get_payroll_rules()
    writer.writerow(["DISCLAIMER: These figures are ESTIMATES ONLY (hours x hourly rate, with overtime as set in BarBoard)."])
    writer.writerow([db.describe_payroll_rules(rules) + " (Settings > Payroll & Overtime)."])
    writer.writerow(["They do NOT include tax withholdings, benefits, other jurisdiction-specific rules (e.g. 7th-day rules, break penalties), or other statutory deductions."])
    writer.writerow(["Do NOT use to issue paychecks without review by a qualified payroll provider or accountant."])
    writer.writerow([])
    writer.writerow([
        "Employee", "Username", "Hourly Rate",
        "Regular Hours", "Overtime Hours", "Total Hours",
        "Regular Pay", f"Overtime Pay ({rules['ot_multiplier']:g}x)", "Total Pay", "Period",
    ])
    period = f"{start_date} to {end_date}"
    for row in summary:
        reg = row.get("regular_hours", max(0.0, row["total_hours"] - row.get("overtime_hours", 0.0)))
        rate = row.get("hourly_rate", 0.0)
        writer.writerow([
            _csv_safe(row["full_name"]), _csv_safe(row["username"]),
            f"{rate:.2f}" if rate else "",
            f"{reg:.2f}",
            f"{row['overtime_hours']:.2f}",
            f"{row['total_hours']:.2f}",
            f"{row.get('regular_pay', 0):.2f}" if rate else "",
            f"{row.get('overtime_pay', 0):.2f}" if rate else "",
            f"{row.get('total_pay', 0):.2f}" if rate else "",
            period,
        ])

    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="payroll_{start_date}_{end_date}.csv"'},
    )


@app.route("/reports/hours-summary")
@role_required(*MANAGER_ROLES)
def hours_summary():
    start_date = request.args.get("start_date", (date.today() - timedelta(days=14)).isoformat())
    end_date   = request.args.get("end_date", date.today().isoformat())
    summary    = db.get_payroll_summary(start_date, end_date)
    return render_template(
        "hours_summary.html",
        summary=summary,
        ot_rule=db.describe_payroll_rules(),
        ot_mult=db.get_payroll_rules()["ot_multiplier"],
        start_date=start_date,
        end_date=end_date,
    )


#
# //Notifications//
#

@app.route("/notifications")
@login_required
def notifications():
    notifs = db.get_notifications(g.user["id"])
    db.mark_notifications_read(g.user["id"])
    return render_template("notifications.html", notifications=notifs)


#
# //PIN Reset (admin)//
#

@app.route("/users/<int:user_id>/reset-pin", methods=["POST"])
@role_required("admin")
def reset_pin(user_id):
    user = db.get_user_by_id(user_id)
    if not user:
        flash("User not found.", "error")
    else:
        db.reset_user_pin(user_id)
        audit("user.reset_pin", f"Cleared {user['full_name']}'s PIN",
              type="user", id=user_id, label=user["full_name"])
        flash(f"PIN cleared for {user['full_name']}.", "success")
    return redirect(url_for("users"))


#
# //Admin: Reset another user's password//
#

@app.route("/users/<int:user_id>/reset-password", methods=["POST"])
@role_required("admin")
def reset_user_password(user_id):
    user = db.get_user_by_id(user_id)
    if not user:
        flash("User not found.", "error")
        return redirect(url_for("users"))
    new_password = request.form.get("new_password", "").strip()
    if len(new_password) < 6:
        flash("New password must be at least 6 characters.", "error")
        return redirect(url_for("edit_user", user_id=user_id))
    db.update_user_password(user_id, new_password)
    audit("user.reset_password", f"Reset {user['full_name']}'s password",
          type="user", id=user_id, label=user["full_name"])
    flash(f"Password reset for {user['full_name']}.", "success")
    return redirect(url_for("edit_user", user_id=user_id))


#
# //Writeups//
#

@app.route("/writeups", methods=["GET"])
@role_required(*MANAGER_ROLES)
def writeups():

    page      = request.args.get("page", 1, type=int)
    per_page  = 50
    all_writeups = db.get_writeups(page=page, per_page=per_page)
    drafts       = db.get_writeup_drafts()
    total        = db.count_all_writeups()
    settings = db.get_writeup_settings()
    return render_template(
        "writeups.html",
        writeups=all_writeups,
        drafts=drafts,
        settings=settings,
        page=page,
        per_page=per_page,
        total=total,
    )


@app.route("/writeups/mine")
@login_required
def my_writeups():
    my = db.get_writeups(user_id=g.user["id"])
    return render_template("writeups_mine.html", writeups=my)


@app.route("/writeups/new", methods=["GET", "POST"])
@role_required(*MANAGER_ROLES)
def new_writeup():
    # //Nobody can write up an admin — including admins writing up themselves//
    # //or another admin. Only non-admin staff can receive writeups.//
    staff = [u for u in db.get_all_users() if u["role"] != "admin"]
    if request.method == "POST":
        user_id = request.form.get("user_id", type=int)
        reason  = request.form.get("notes", "").strip()   # field is named "notes" in DB; label is "Reason"
        target  = db.get_user_by_id(user_id) if user_id else None
        if not user_id or not target:
            flash("Please select a staff member.", "error")
        elif target["role"] == "admin":
            flash("Admin accounts cannot be issued writeups.", "error")
        elif not reason:
            flash("Reason is required.", "error")
        else:
            _, suspended = db.create_writeup(user_id, g.user["id"], reason)
            name = target["full_name"]
            audit("writeup.create", f"Issued a write-up to {name}", type="writeup", label=name,
                  details={"reason": reason})
            if suspended:
                db.log_audit(None, "System", "user.auto_suspend",
                             f"{name}'s account was suspended automatically (write-up threshold reached)",
                             "user", user_id, name)
            if suspended:
                flash(
                    f"Writeup issued for {name}. Account has been automatically suspended (threshold reached).",
                    "warning",
                )
            else:
                flash(f"Writeup issued for {name}.", "success")
            return redirect(url_for("writeups"))
    preselect_user = request.args.get("user_id", type=int)
    return render_template("writeup_form.html", staff=staff, preselect_user=preselect_user)


@app.route("/writeups/<int:writeup_id>/delete", methods=["POST"])
@role_required("admin")
def delete_writeup(writeup_id):
    w = db.get_writeup(writeup_id)
    db.delete_writeup(writeup_id, g.user["id"])
    if w:
        audit("writeup.delete", f"Removed a write-up for {_uname(w['user_id'])}", type="writeup", id=writeup_id,
              label=_uname(w["user_id"]), details={"snapshot": dict(w)})
    flash("Writeup removed.", "success")
    return redirect(url_for("writeups"))


#
# //Review auto-detected drafts (lateness / no-show)//
#

def _review_redirect():
    # //Whitelisted landing pages only — never an arbitrary URL from the form//
    return redirect(url_for("no_shows" if request.form.get("from_page") == "no_shows" else "writeups"))


def _draft_for_review(writeup_id):
    """Return the draft if the current user may review it; otherwise flash why and return None."""
    w = db.get_writeup(writeup_id)
    if not w or w["status"] != "draft":
        flash("That draft has already been reviewed.", "warning")
        return None
    if w["user_id"] == g.user["id"]:
        flash("You cannot review a writeup draft about yourself — ask another manager or an admin.", "error")
        return None
    return w


@app.route("/writeups/<int:writeup_id>/confirm", methods=["POST"])
@role_required(*MANAGER_ROLES)
def confirm_writeup(writeup_id):
    w = _draft_for_review(writeup_id)
    if w:
        user_id, suspended = db.confirm_writeup(writeup_id, g.user["id"])
        if user_id is None:
            flash("That draft has already been reviewed.", "warning")
        else:
            target = db.get_user_by_id(user_id)
            name = target["full_name"] if target else "Staff member"
            audit("writeup.confirm", f"Confirmed a write-up draft for {name}", type="writeup", id=writeup_id, label=name)
            if suspended:
                db.log_audit(None, "System", "user.auto_suspend",
                             f"{name}'s account was suspended automatically (write-up threshold reached)",
                             "user", user_id, name)
                flash(f"Writeup confirmed for {name}. Account has been automatically suspended (threshold reached).", "warning")
            else:
                flash(f"Writeup confirmed for {name}.", "success")
    return _review_redirect()


@app.route("/writeups/<int:writeup_id>/dismiss", methods=["POST"])
@role_required(*MANAGER_ROLES)
def dismiss_writeup(writeup_id):
    if _draft_for_review(writeup_id):
        _w = db.get_writeup(writeup_id)
        db.dismiss_writeup(writeup_id, g.user["id"])
        audit("writeup.dismiss", f"Dismissed a write-up draft for {_uname(_w['user_id']) if _w else 'a staff member'}",
              type="writeup", id=writeup_id, label=_uname(_w["user_id"]) if _w else None)
        flash("Draft dismissed. No writeup was issued.", "success")
    return _review_redirect()


#
# //No-Shows//
#

@app.route("/no-shows")
@role_required(*MANAGER_ROLES)
def no_shows():
    settings   = db.get_writeup_settings()
    buffer     = settings.get("noshow_buffer_minutes", 0)
    check_date = request.args.get("date", date.today().isoformat())
    results    = db.get_no_shows(check_date=check_date, buffer_minutes=buffer)
    return render_template("no_shows.html", results=results, check_date=check_date, settings=settings)


@app.route("/no-shows/flag", methods=["POST"])
@role_required(*MANAGER_ROLES)
def flag_no_show():
    user_id    = request.form.get("user_id", type=int)
    shift_date = request.form.get("shift_date")
    if not user_id or not shift_date:
        flash("Invalid request.", "error")
        return redirect(url_for("no_shows"))
    writeup_id, suspended = db.issue_no_show_writeup(user_id, shift_date, g.user["id"])
    target = db.get_user_by_id(user_id)
    name = target["full_name"] if target else "Staff member"
    if writeup_id is None:
        flash("Admin accounts cannot be issued writeups.", "error")
    elif suspended:
        flash(f"No-show writeup issued for {name}. Account auto-suspended (threshold reached).", "warning")
    else:
        flash(f"No-show writeup issued for {name}.", "success")
    return redirect(url_for("no_shows"))


#
# //Account Unlock (admin)//
#

@app.route("/users/<int:user_id>/unlock", methods=["POST"])
@role_required("admin")
def unlock_user(user_id):
    user = db.get_user_by_id(user_id)
    if not user:
        flash("User not found.", "error")
    else:
        db.unlock_user(user_id)
        audit("user.unlock", f"Unlocked {user['full_name']}'s suspended account",
              type="user", id=user_id, label=user["full_name"])
        flash(f"{user['full_name']}'s account has been unlocked.", "success")
    return redirect(url_for("users"))


#
# //AJAX helpers//
#

@app.route("/api/user-shifts")
@csrf.exempt
@login_required
def api_user_shifts():
    user_id    = request.args.get("user_id", type=int)
    week_start = request.args.get("week")
    if not user_id or not week_start:
        return jsonify([])
    shifts = db.get_shifts_for_user_week(user_id, week_start)
    return jsonify([dict(s) for s in shifts])


@app.route("/api/shift-move", methods=["POST"])
@csrf.exempt
@role_required(*MANAGER_ROLES)
def api_shift_move():
    """Drag-and-drop shift date reassignment."""
    data       = request.get_json(force=True)
    shift_id   = data.get("shift_id")
    new_date   = data.get("new_date")
    shift = db.get_shift_by_id(shift_id)
    if not shift or not new_date:
        return jsonify({"ok": False, "error": "Invalid data"}), 400

    db.update_shift(
        shift_id,
        shift["user_id"],
        new_date,
        shift["start_time"],
        shift["end_time"],
        shift["role_label"],
        shift["notes"] or "",
    )
    if new_date != shift["day_date"]:
        audit("shift.move", f"Moved shift #{shift_id} ({_shift_text(shift)}, {_uname(shift['user_id'])}) to {new_date}",
              type="shift", id=shift_id, label=_shift_text(shift),
              details={"changes": {"date": [shift["day_date"], new_date]}})
    return jsonify({"ok": True, "new_month": new_date[:7]})


#
#
# //Trusted Device Management (multi-device, hashed tokens)//
#

DEVICE_COOKIE     = "bb_device_token"
DEVICE_COOKIE_MAX = 60 * 60 * 24 * 365 * 5   # 5 years


@app.route("/settings/devices/register", methods=["POST"])
@role_required("admin")
def register_device():
    label = request.form.get("label", "").strip() or "Unnamed Device"
    raw   = db.register_trusted_device(label, g.user["id"])
    audit("device.register", f"Registered trusted device '{label}'", type="device", label=label)
    flash(
        f"Device '{label}' registered. The token has been set in this browser's cookie. "
        "The raw token is shown once — copy it if you need it elsewhere.",
        "success",
    )
    resp = make_response(redirect(url_for("settings")))
    resp.set_cookie(
        DEVICE_COOKIE, raw,
        max_age=DEVICE_COOKIE_MAX,
        httponly=True,
        samesite="Lax",
        secure=_FORCE_HTTPS,
    )
    return resp


@app.route("/settings/devices/<int:device_id>/revoke", methods=["POST"])
@role_required("admin")
def revoke_device(device_id):
    _dev = next((d for d in db.get_trusted_devices() if d["id"] == device_id), None)
    ok = db.revoke_trusted_device(device_id)
    if ok:
        audit("device.revoke", f"Revoked trusted device '{_dev['label'] if _dev else device_id}'",
              type="device", id=device_id, label=_dev["label"] if _dev else None)
    flash("Device revoked." if ok else "Device not found.", "success" if ok else "error")
    resp = make_response(redirect(url_for("settings")))
    # //Clear the cookie on the current browser too (won't affect other devices)//
    resp.delete_cookie(DEVICE_COOKIE)
    return resp


#
# //Leave / Time-Off Requests//
#

@app.route("/time-off", methods=["GET", "POST"])
@login_required
def time_off():
    if request.method == "POST":
        rtype     = request.form.get("request_type", "").strip()
        date_from = request.form.get("date_from", "").strip()
        date_to   = request.form.get("date_to", date_from).strip() or date_from
        reason    = request.form.get("reason", "").strip()
        if rtype not in db.LEAVE_TYPES:
            flash("Invalid request type.", "error")
        elif not date_from:
            flash("A date is required.", "error")
        else:
            db.create_leave_request(g.user["id"], rtype, date_from, date_to, reason,
                                     link=url_for("time_off"))
            flash("Request submitted — waiting for manager approval.", "success")
        return redirect(url_for("time_off"))

    # //Managers see all requests; staff see only their own//
    if g.user["role"] in MANAGER_ROLES:
        reqs = db.get_leave_requests()
    else:
        reqs = db.get_leave_requests(user_id=g.user["id"])

    return render_template("time_off.html", requests=reqs, leave_types=db.LEAVE_TYPES)


@app.route("/time-off/<int:req_id>/review", methods=["POST"])
@role_required(*MANAGER_ROLES)
def review_time_off(req_id):
    status      = request.form.get("status")
    admin_notes = request.form.get("admin_notes", "").strip()
    with db.get_conn() as conn:
        _lr = conn.execute("SELECT * FROM leave_requests WHERE id=?", (req_id,)).fetchone()
    freed = db.review_leave_request(req_id, status, g.user["id"], admin_notes,
                                    link=url_for("time_off"))
    if freed is not None and _lr:
        who = _uname(_lr["user_id"])
        audit("leave.review", f"{(status or '').title()} {who}'s {_lr['request_type']} request "
                              f"({_lr['date_from']} → {_lr['date_to']})"
                              + (f"; {freed} shift(s) unassigned" if freed else ""),
              type="leave", id=req_id, label=who,
              details={"status": status, "notes": admin_notes, "shifts_unassigned": freed})
    if freed is None:
        flash("Request not found or already reviewed.", "error")
    elif freed:
        flash(f"Request approved. {freed} upcoming shift(s) are now unassigned and need cover — see the schedule.", "warning")
    else:
        flash(f"Request {status}.", "success")
    return redirect(url_for("time_off"))


def _audit_filters():
    """The filters from the query string, validated. Shared by the page and the CSV download."""
    category = request.args.get("category", "")
    if category not in dict(db.AUDIT_CATEGORIES):
        category = ""
    actor_id = request.args.get("actor", type=int)
    q        = request.args.get("q", "").strip()[:100]

    def _day(name):
        v = request.args.get(name, "").strip()
        try:
            return date.fromisoformat(v).isoformat()
        except ValueError:
            return ""
    return category, actor_id, q, _day("from"), _day("to")


@app.route("/audit-log")
@role_required("admin")
def audit_log():
    """Who changed what. Read-only: nothing in the app can edit or delete an entry."""
    page = max(1, request.args.get("page", 1, type=int) or 1)
    category, actor_id, q, date_from, date_to = _audit_filters()

    per_page = 50
    rows, total = db.get_audit_log(category, actor_id, q, date_from, date_to, page, per_page)
    entries = []
    for r in rows:
        e = dict(r)
        try:
            e["det"] = json.loads(r["details"]) if r["details"] else None
        except ValueError:
            e["det"] = None
        e["category"] = (r["action"] or "").split(".")[0]
        entries.append(e)
    filters = {"category": category, "actor": actor_id or "", "q": q, "from": date_from, "to": date_to}
    return render_template(
        "audit_log.html", entries=entries, total=total, page=page, per_page=per_page,
        pages=max(1, (total + per_page - 1) // per_page), filters=filters,
        categories=db.AUDIT_CATEGORIES, category_names=dict(db.AUDIT_CATEGORIES),
        actors=db.get_audit_actors(),
        query={k: v for k, v in filters.items() if v != ""},
    )


def _csv_safe(v):
    """Stop spreadsheets from running a cell as a formula (a name or note starting with = + - @)."""
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


@app.route("/audit-log.csv")
@role_required("admin")
def audit_log_csv():
    """Download the (filtered) audit log. Opens cleanly in Excel, including non-Latin names."""
    category, actor_id, q, date_from, date_to = _audit_filters()
    rows = db.export_audit_log(category, actor_id, q, date_from, date_to)
    names = dict(db.AUDIT_CATEGORIES)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["ID", "When", "Who", "Area", "Action", "Target type", "Target", "Summary", "Details (JSON)"])
    for r in rows:
        w.writerow([r["id"], r["created_at"], _csv_safe(r["actor_name"]),
                    names.get((r["action"] or "").split(".")[0], ""), _csv_safe(r["action"]),
                    _csv_safe(r["target_type"]), _csv_safe(r["target_label"]),
                    _csv_safe(r["summary"]), _csv_safe(r["details"])])
    audit("system.audit_export", f"Downloaded the audit log as CSV ({len(rows)} entries"
          + (", filtered" if any((category, actor_id, q, date_from, date_to)) else "") + ")",
          details={"entries": len(rows), "filters": {k: v for k, v in
                   (("area", category), ("actor", actor_id), ("search", q), ("from", date_from), ("to", date_to)) if v}})
    return Response(
        "\ufeff" + out.getvalue(),                        # //BOM so Excel reads UTF-8 (Persian etc.)//
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=audit-log-{date.today().isoformat()}.csv",
                 "Cache-Control": "no-store"},
    )


@app.route("/settings", methods=["GET"])
@role_required("admin")
def settings():
    s = db.get_writeup_settings()
    locked = db.get_locked_through()
    today = date.today()
    last_sunday = today - timedelta(days=(today.weekday() + 1) % 7 or 7)   # //end of the last full Mon-Sun week//
    return render_template("settings.html", settings=s, devices=db.get_trusted_devices(),
                           payroll=db.get_payroll_rules(), ot_rule=db.describe_payroll_rules(),
                           locked_through=locked,
                           lock_suggestion=(last_sunday if not locked or last_sunday.isoformat() > locked
                                            else date.fromisoformat(locked)).isoformat(),
                           lock_max=(today - timedelta(days=1)).isoformat())


def _audit_settings(section, before, after, fields):
    ch = _changes(before, after, fields)
    if ch:
        audit("settings.update", f"Changed {section} settings: {_changes_text(ch)}",
              type="settings", label=section, details={"changes": ch})


@app.route("/settings/save", methods=["POST"])
@role_required("admin")
def save_settings():
    section = request.form.get("section")
    current = db.get_writeup_settings()
    try:
        before_pay = db.get_payroll_rules()
        if section == "writeups":
            threshold        = int(request.form.get("suspension_threshold", current["suspension_threshold"]))
            enabled          = bool(request.form.get("suspension_enabled"))
            lateness_minutes = int(request.form.get("lateness_minutes", current["lateness_minutes"]))
            db.update_writeup_settings(threshold, enabled, current["noshow_buffer_minutes"], lateness_minutes)
            _audit_settings("write-up", current, db.get_writeup_settings(),
                            ("suspension_threshold", "suspension_enabled", "lateness_minutes"))
            flash("Writeup settings saved.", "success")
        elif section == "noshow":
            buffer = int(request.form.get("noshow_buffer_minutes", current["noshow_buffer_minutes"]))
            db.update_writeup_settings(current["suspension_threshold"], current["suspension_enabled"], buffer, current["lateness_minutes"])
            _audit_settings("no-show", current, db.get_writeup_settings(), ("noshow_buffer_minutes",))
            flash("No-show settings saved.", "success")
        elif section == "payroll":
            db.update_payroll_rules(
                request.form.get("weekly_ot_hours", ""),
                request.form.get("daily_ot_hours", "") or 0,
                request.form.get("ot_multiplier", ""),
            )
            _audit_settings("payroll & overtime", before_pay, db.get_payroll_rules(),
                            ("weekly_ot_hours", "daily_ot_hours", "ot_multiplier"))
            flash("Payroll & overtime settings saved.", "success")
        elif section == "payroll_lock":
            old = db.get_locked_through()
            unlock = request.form.get("action") == "unlock"
            wanted = None if unlock else request.form.get("locked_through", "").strip()
            if not unlock and not wanted:
                flash("Pick the last day to lock.", "error")
                return redirect(url_for("settings"))
            ok, msg = db.set_locked_through(wanted)
            if not ok:
                flash(msg, "error")
            else:
                new = db.get_locked_through()
                if new != old:
                    if new is None:
                        audit("payroll.unlock", f"Unlocked payroll (was locked through {old})",
                              type="settings", label="payroll lock", details={"changes": {"locked_through": [old, ""]}})
                    elif old is None or new > old:
                        audit("payroll.lock", f"Locked payroll through {new}" + (f" (was {old})" if old else ""),
                              type="settings", label="payroll lock", details={"changes": {"locked_through": [old or "", new]}})
                    else:
                        audit("payroll.unlock", f"Moved the payroll lock back from {old} to {new}: records after {new} can be edited again",
                              type="settings", label="payroll lock", details={"changes": {"locked_through": [old, new]}})
                flash("Payroll unlocked." if new is None else f"Payroll locked through {new}.", "success")
    except (ValueError, KeyError):
        flash("Invalid value — settings not saved.", "error")
    return redirect(url_for("settings"))


#
# //Background: auto-draft no-show writeups//
#

def _noshow_background_worker():
    """Check for no-shows every 60 seconds and create draft writeups for manager review."""
    _time.sleep(10)          # brief startup delay — let the app fully init
    while True:
        try:
            db.auto_draft_noshow_writeups()
        except Exception:
            logging.exception("no-show background worker failed")
        _time.sleep(60)


_noshow_thread = threading.Thread(target=_noshow_background_worker, daemon=True)
_noshow_thread.start()


@app.errorhandler(Exception)
def _log_unhandled(e):
    # //Normal HTTP errors (404, 405, 403, 400...) are not bugs: keep their status, don't log a traceback//
    if isinstance(e, HTTPException):
        return e
    logging.exception("Unhandled exception")
    raise e


if __name__ == "__main__":
    try:
        _port = int(os.environ.get("PORT", "").strip() or 5050)
    except ValueError:
        _port = 5050
    print(f"Data: {db.DB_PATH}")
    app.run(debug=True, host="0.0.0.0", port=_port if 1 <= _port <= 65535 else 5050)

