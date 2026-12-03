"""
cli.py — command-line recovery tools that run WITHOUT starting BarBoard itself.

    python app.py --reset-password
    BarBoard.exe  --reset-password          (run from a terminal)

How --reset-password works
  1. The terminal asks for the username of an ADMIN account (staff/manager accounts are refused).
  2. A tiny one-use web page opens in your browser: the username is shown (not editable) with
     "new password" + "confirm new password".
  3. After you submit, the page closes itself and the command exits.

The page is served on 127.0.0.1 only, so other computers on the network cannot reach it, on a
random port, behind a secret one-time link. It is exposed to the network ONLY if you ask for it
in the command:   --host 0.0.0.0
Other options:  --port N   --no-browser

It works on the same database the app would use for that launch mode (see database.get_data_dir)
and never prints the password.
"""

import html
import os
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

MIN_PASSWORD = 6
TIMEOUT_SECONDS = 10 * 60
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


# ─────────────────────────────  page  ─────────────────────────────

_PAGE = """<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Reset password — BarBoard</title>
<link rel="stylesheet" href="/static/style.css">
<style>
  .login-body {{
    min-height: 100vh;
    background:
      radial-gradient(ellipse at 20% 50%, rgba(209,137,47,0.18) 0%, transparent 55%),
      linear-gradient(160deg, #1f1a12 0%, #1a1611 40%, #120f0a 100%);
    display: flex; align-items: center; justify-content: center;
  }}
</style>
</head>
<body class="login-body">
<div class="login-wrap">
  <div class="login-card">
    <div class="login-logo">
      <div class="login-icon">🔑</div>
      <h1 class="login-title">Reset password</h1>
      <p class="login-sub">Admin account recovery</p>
    </div>
    {body}
  </div>
</div>
</body>
</html>
"""

_FORM = """
    {error}
    <form method="post" class="login-form" autocomplete="off">
      <input type="hidden" name="token" value="{token}">
      <div class="field-group">
        <label class="field-label">Username</label>
        <div class="field-input" style="opacity:.75;cursor:not-allowed;user-select:all;">{username}</div>
      </div>
      <div class="field-group">
        <label for="password" class="field-label">New password</label>
        <input type="password" id="password" name="password" class="field-input"
               placeholder="At least {minlen} characters" required autofocus autocomplete="new-password">
      </div>
      <div class="field-group">
        <label for="confirm_password" class="field-label">Confirm new password</label>
        <input type="password" id="confirm_password" name="confirm_password" class="field-input"
               placeholder="Repeat new password" required autocomplete="new-password">
      </div>
      <button type="submit" class="btn btn-primary btn-block">Set new password</button>
    </form>
"""

_DONE = """
    <div class="flash flash-success"><span class="flash-icon">✔</span>
      Password updated for <strong>{username}</strong>.{extra}</div>
    <p class="login-sub" style="margin-top:1rem;">You can close this tab and log in to BarBoard.</p>
"""


def _render(body):
    return _PAGE.format(body=body).encode("utf-8")


def _form(username, token, error=None):
    err = (f'<div class="flash flash-error"><span class="flash-icon">✖</span> {html.escape(error)}</div>'
           if error else "")
    return _render(_FORM.format(error=err, token=html.escape(token),
                                username=html.escape(username), minlen=MIN_PASSWORD))


# ─────────────────────────────  one-use server  ─────────────────────────────

def _static_dir():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "static")


class _ResetServer(ThreadingHTTPServer):
    allow_reuse_address = False   # never share the port with another listener
    daemon_threads = True         # an idle browser connection must not block shutdown

    def __init__(self, addr, db, target, token):
        super().__init__(addr, _Handler)
        self.db, self.target, self.token = db, target, token
        self.result = None        # set to a message when the password was changed


class _Handler(BaseHTTPRequestHandler):
    server_version = "BarBoardReset"
    sys_version = ""

    def log_message(self, *a):    # quiet: nothing about requests (or the link) goes to the terminal
        pass

    def _send(self, code, body=b"", ctype="text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(body)

    def _token_ok(self, supplied):
        return secrets.compare_digest(supplied.encode(), self.server.token.encode())

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        prefix = "/reset/"
        if path.startswith(prefix) and self._token_ok(path[len(prefix):]):
            return self._send(200, _form(self.server.target["username"], self.server.token))
        self._send(404, b"Not found", "text/plain")

    def _static(self, rel):
        root = os.path.realpath(_static_dir())
        full = os.path.realpath(os.path.join(root, rel))
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            return self._send(404, b"Not found", "text/plain")
        ctype = {".css": "text/css", ".woff2": "font/woff2"}.get(os.path.splitext(full)[1])
        if ctype is None:                          # only the stylesheet and its fonts
            return self._send(404, b"Not found", "text/plain")
        with open(full, "rb") as f:
            self._send(200, f.read(), ctype)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        prefix = "/reset/"
        if not (path.startswith(prefix) and self._token_ok(path[len(prefix):])):
            return self._send(404, b"Not found", "text/plain")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > 4096:
            return self._send(400, b"Bad request", "text/plain")
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        get = lambda k: (form.get(k) or [""])[0]
        if not self._token_ok(get("token")):       # hidden field must match too
            return self._send(403, b"Forbidden", "text/plain")

        pw, confirm = get("password"), get("confirm_password")
        tgt = self.server.target
        if len(pw) < MIN_PASSWORD:
            return self._send(200, _form(tgt["username"], self.server.token,
                                         f"Password must be at least {MIN_PASSWORD} characters."))
        if pw != confirm:
            return self._send(200, _form(tgt["username"], self.server.token, "Passwords do not match."))

        # // The account comes from the server, never from the form: a posted 'username' is ignored //
        db = self.server.db
        db.update_user_password(tgt["id"], pw)
        db.clear_login_failures(tgt["id"])          # also lifts a failed-login lockout
        reactivated = not tgt["active"]
        db.log_audit(None, "System (command line)", "user.reset_password",
                     f"Password reset for '{tgt['username']}' with --reset-password"
                     + (" (suspended account re-activated)" if reactivated else ""),
                     "user", tgt["id"], tgt["full_name"] if "full_name" in tgt.keys() else tgt["username"])
        if reactivated:
            with db.get_conn() as conn:
                conn.execute("UPDATE users SET active=1 WHERE id=?", (tgt["id"],))
                conn.commit()
        extra = " The account was suspended and has been re-activated." if reactivated else ""
        self.server.result = f"Password updated for '{tgt['username']}'.{extra}"
        self._send(200, _render(_DONE.format(username=html.escape(tgt["username"]), extra=html.escape(extra))))
        threading.Thread(target=self.server.shutdown, daemon=True).start()


# ─────────────────────────────  command  ─────────────────────────────

def _admin_by_username(db, name):
    """The ADMIN account with this username, or None (staff/managers are never returned)."""
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT id, username, full_name, active FROM users "
            "WHERE role='admin' AND lower(username)=lower(?)", (name.strip(),)
        ).fetchone()


def _lan_ip():
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))      # no packet is sent; just picks the outgoing interface
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _parse(argv):
    opts = {"host": "127.0.0.1", "port": 0, "browser": True}
    it = iter(argv)
    for a in it:
        if a == "--host":
            opts["host"] = next(it, "")
        elif a == "--port":
            try:
                opts["port"] = int(next(it, ""))
            except ValueError:
                return None
        elif a == "--no-browser":
            opts["browser"] = False
        elif a != "--reset-password":
            return None
    if not opts["host"] or not (0 <= opts["port"] <= 65535):
        return None
    return opts


def reset_password(argv=None, ask=input):
    """Terminal step + one-use web page. Returns a process exit code (0 = password changed)."""
    import database as db

    opts = _parse(list(argv or []))
    if opts is None:
        print("Usage: --reset-password [--host ADDRESS] [--port N] [--no-browser]")
        return 2

    print("BarBoard — reset an admin password")
    print(f"Database: {db.DB_PATH}")

    # // Do not let sqlite create an empty database as a side effect of the wrong location //
    if not os.path.exists(db.DB_PATH):
        print("No database found there, so there is nothing to reset.")
        print("Run it the same way you normally start BarBoard (same folder / same install).")
        return 1
    db.init_db()   # // idempotent; makes sure lockout columns exist on older databases //

    target = None
    for _ in range(3):
        name = ask("Admin username: ")
        if not name.strip():
            continue
        target = _admin_by_username(db, name)
        if target:
            break
        print("There is no admin account with that username.")   # same answer for staff and unknown names
    if target is None:
        print("Nothing was changed.")
        return 1

    token = secrets.token_urlsafe(24)
    try:
        server = _ResetServer((opts["host"], opts["port"]), db, target, token)
    except OSError as e:
        print(f"Could not open the reset page ({e}). Try another --port.")
        return 1
    port = server.server_address[1]
    host = opts["host"]
    exposed = host not in LOCAL_HOSTS
    shown_host = _lan_ip() if host in ("0.0.0.0", "::") else ("127.0.0.1" if host == "localhost" else host)
    url = f"http://{shown_host}:{port}/reset/{token}"

    timer = threading.Timer(TIMEOUT_SECONDS, server.shutdown)
    timer.daemon = True
    try:
        if exposed:
            print("\nWARNING: --host makes this page reachable from other computers. Anyone who has the "
                  "link below can set the password; it works once and expires in "
                  f"{TIMEOUT_SECONDS // 60} minutes.")
        else:
            print("\nThe reset page is open on this computer only (127.0.0.1); the network cannot reach it.")
        print(f"\n  {url}\n")
        print(f"Set the new password in the browser (Ctrl+C to cancel; expires in {TIMEOUT_SECONDS // 60} minutes).",
              flush=True)
        if opts["browser"]:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        timer.start()
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        timer.cancel()
        server.server_close()

    if server.result:
        print(server.result)
        print("Log in with the new password. (Browsers that are already logged in stay logged in.)")
        return 0
    print("Cancelled or timed out. Nothing was changed.")
    return 1


def main(argv):
    """argv = everything after the program name."""
    if "--reset-password" in argv:
        try:
            return reset_password(argv)
        except (KeyboardInterrupt, EOFError):      # Ctrl+C / closed input at the username prompt
            print("\nCancelled. Nothing was changed.")
            return 1
    print("Usage: --reset-password [--host ADDRESS] [--port N] [--no-browser]")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
