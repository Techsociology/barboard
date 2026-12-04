"""Smoke-test a BUILT BarBoard executable (the PyInstaller output), not the Python source.

    python tests/smoke_binary.py dist/BarBoard         # Linux
    python tests/smoke_binary.py dist\\BarBoard.exe     # Windows

Why this exists: the normal tests run the source. A PyInstaller build can succeed and still produce
a binary that crashes on launch (a missing hidden import, templates/static not bundled, ...).
This starts the real binary on a free port with its own temp database, then checks:
  1. it starts and answers HTTP                         (binary + bundled Python deps)
  2. bundled static files are served                    (static/ was packed)
  3. first-run setup works over real HTTP + CSRF        (templates/ packed, database layer works)
  4. the owner can open dashboard, audit log, CSV       (newer pages render from the packed templates)
  5. the database file landed where BARBOARD_DB said
  6. `--reset-password` runs inside the binary          (the 'cli' hidden import)
Needs only the standard library. Not named test_*.py on purpose: run_all.py needs no binary.
Exit code 0 = pass.
"""
import http.cookiejar
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

START_TIMEOUT = 90      # // one-file builds unpack to a temp dir on first start (slow on CI) //
passed, failed = 0, []


def ck(label, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  ok    {label}")
    else:
        failed.append(label)
        print(f"  FAIL  {label}  {extra}")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main():
    if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
        print(f"Usage: python {sys.argv[0]} <path to built BarBoard binary>")
        return 2
    exe = os.path.abspath(sys.argv[1])
    work = tempfile.mkdtemp(prefix="bb_smoke_")
    db_file = os.path.join(work, "smoke.db")
    port = free_port()
    base = f"http://127.0.0.1:{port}"

    env = {k: v for k, v in os.environ.items() if not k.startswith("BARBOARD_")}
    env.update({"PORT": str(port), "BARBOARD_DB": db_file, "PYTHONUNBUFFERED": "1"})
    log_path = os.path.join(work, "server.log")
    log = open(log_path, "wb")
    print(f"Binary: {exe}\nPort:   {port}\nData:   {work}")

    # // Own cwd so nothing is written next to the binary or into the repo //
    proc = subprocess.Popen([exe], cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        # ── 1. starts and answers ────────────────────────────────────────────
        print("\n[1] starts and answers HTTP")
        up, t0 = False, time.time()
        while time.time() - t0 < START_TIMEOUT:
            if proc.poll() is not None:
                break
            try:
                urllib.request.urlopen(base + "/setup", timeout=3).read()
                up = True
                break
            except Exception:
                time.sleep(0.5)
        ck("server came up (/setup answers)", up,
           f"(exit={proc.poll()} after {time.time() - t0:.0f}s)")
        if not up:
            return finish(log, log_path)
        print(f"        up after {time.time() - t0:.1f}s")

        # // Cookie-keeping opener: CSRF token lives in the session cookie //
        jar = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

        def get(path):
            try:
                with op.open(base + path, timeout=20) as r:
                    return r.status, r.read().decode("utf-8", "replace"), r.geturl()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode("utf-8", "replace"), path

        def post(path, data):
            body = urllib.parse.urlencode(data).encode()
            try:
                with op.open(urllib.request.Request(base + path, data=body), timeout=20) as r:
                    return r.status, r.read().decode("utf-8", "replace"), r.geturl()
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode("utf-8", "replace"), path

        # ── 2. bundled static files ──────────────────────────────────────────
        print("\n[2] bundled static files")
        for f in ("/static/style.css", "/static/app.js"):
            code, body, _ = get(f)
            ck(f"{f} served and not empty", code == 200 and len(body) > 100, f"(HTTP {code}, {len(body)} bytes)")

        # ── 3. first-run setup ───────────────────────────────────────────────
        print("\n[3] first-run setup over HTTP")
        code, page, _ = get("/")
        ck("fresh database -> redirected to /setup", code == 200 and 'name="confirm_password"' in page)
        m = re.search(r'name="csrf_token" value="([^"]+)"', page)
        ck("setup page has a CSRF token", bool(m))
        if not m:
            return finish(log, log_path)
        code, page, url = post("/setup", {
            "csrf_token": m.group(1), "full_name": "Smoke Owner", "username": "smoke",
            "password": "smoke-pass-1", "confirm_password": "smoke-pass-1"})
        ck("setup accepted -> lands on the dashboard", code == 200 and "/dashboard" in url, f"(HTTP {code}, {url})")
        ck("dashboard shows the new owner", "Smoke Owner" in page)

        # ── 4. packed templates for the other pages ──────────────────────────
        print("\n[4] other pages render from the packed templates")
        for path in ("/audit-log", "/settings", "/timeclock/admin", "/open-shifts"):
            code, body, _ = get(path)
            ck(f"{path} -> 200", code == 200 and "Traceback" not in body, f"(HTTP {code})")
        code, body, _ = get("/audit-log.csv")
        ck("/audit-log.csv has the setup entry", code == 200 and "system.setup" in body, f"(HTTP {code})")

        # ── 5. database location ─────────────────────────────────────────────
        print("\n[5] database location")
        ck("BARBOARD_DB honoured (file created, not empty)",
           os.path.isfile(db_file) and os.path.getsize(db_file) > 0)
        ck("nothing written next to the binary",
           not os.path.exists(os.path.join(os.path.dirname(exe), "barboard.db")))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        log.close()

    # ── 6. recovery command inside the binary ────────────────────────────────
    print("\n[6] --reset-password runs inside the binary")
    # // Closed stdin -> the username prompt hits EOF -> "Cancelled", exit 1. Proves 'cli' was bundled. //
    r = subprocess.run([exe, "--reset-password", "--no-browser"], cwd=work, env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=60)
    out = r.stdout + r.stderr
    ck("cli module found (no ImportError / traceback)", "Traceback" not in out and "No module named" not in out, out[-300:])
    ck("exits cleanly with 'Cancelled' (exit 1)", r.returncode == 1 and "Cancelled" in out, f"(exit {r.returncode})")

    return finish(None, log_path)


def finish(log, log_path):
    if log:
        log.close()
    if failed:
        print("\n── server output ──")
        try:
            print(open(log_path, "rb").read().decode("utf-8", "replace")[-3000:])
        except OSError:
            pass
    total = passed + len(failed)
    print(f"\n{passed}/{total} passed")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
