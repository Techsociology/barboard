# BarBoard

Self-hosted bar staff management — scheduling, time clock, tip pool, and payroll estimates. Runs on any PC or Raspberry Pi; staff access it from any phone or laptop on the same WiFi.

![Python](https://img.shields.io/badge/Python-3.9%2B-blue)
![Flask](https://img.shields.io/badge/Flask-3.0-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

> **Hobbyist project** — personally tested and stable for day-to-day use, but not a certified payroll or HR system. See the [disclaimer](#payroll--compliance-disclaimer) below.

<p align="center">
  <img src="./images/BarBoard-01.png" width="600" />
</p>

---

## Features

| Module | |
|---|---|
| 📅 Schedule | Monthly calendar, shift assignment, colour-coded attendance |
| 🕐 Time Clock | PIN-protected, trusted-device lock, punctuality tracking |
| 🔁 Shift Swaps | Staff request → target accepts → manager approves |
| 🙋 Open Shifts | Unassigned shifts (new, or freed by approved time off) → staff claim → manager approves; blocked by missing cert, time off, overlap |
| 🏖️ Leave Requests | Vacation / sick / personal — manager approve/reject. Approval unassigns the person's upcoming shifts so a manager can find cover, and approved leave is never flagged as a no-show |
| ✍️ Writeups | Manual, plus auto-detected lateness / no-show **drafts** that a manager must confirm or dismiss |
| 💰 Tip Pool | Distribute by hours worked, role snapshot, full audit trail |
| 📊 Payroll Estimates | Hours × rate + overtime by one configurable rule (default: over 40 h/week at 1.5×; optional daily limit) |
| 📤 Reports & Exports | Hours summary, time-clock CSV, payroll CSV, printable schedule PDF |
| 🔒 Payroll Lock | Admin locks a paid period (Settings → Payroll). Time records on or before the locked day can't be edited or deleted — and their staff accounts can't be deleted — until unlocked. Open clock-ins must be closed first; locks, unlocks and blocked attempts go to the audit log |
| 📜 Audit Log | Admin-only record of who changed what: time-record edits and deletions, pay rates, roles, password/PIN resets, settings, leave and swap decisions, schedule changes, write-ups. Append-only (nothing can edit or delete an entry); passwords and PINs are never written to it. Filterable, with a CSV download (opens in Excel, formula-safe) |
| 🏠 Dashboard | Today's shifts, late clock-ins, no-shows, pending approvals |

---

## Quick Start

```bash
git clone https://github.com/techsociology/barboard.git
cd barboard
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open `http://localhost:5050` on the computer running BarBoard. The first time, you are asked to create the owner account (name, username, password); that account is an admin and is logged in straight away. There is no default login.

> First-time setup only works from the computer running BarBoard (`localhost`), so nobody else on the network can claim the owner account first. For a headless server, set `ALLOW_REMOTE_SETUP=1` for the first run, create the account, then remove it. Databases created by older versions keep their existing accounts.

> `python app.py` is the development entry point: it runs in Flask debug mode and listens on all network interfaces. For everyday use on a shared network, run the packaged build (it serves through Waitress, without debug mode).

---

## Accessing from Other Devices

1. Find the host machine's local IP — Windows: `ipconfig`, Mac/Linux: `ip addr`
2. On any device on the same WiFi open `http://<that-ip>:5050` (use your own number if you changed `PORT`)
3. No app install needed, works in any browser

---

## Data & Backups

Everything is stored in a single SQLite file — `barboard.db`, created automatically on first run.

| How you run it | Where the DB lives |
|---|---|
| `python app.py` | Next to `app.py` in the project folder |
| Windows `.exe` run directly (portable, not installed) | Same folder as `BarBoard.exe` |
| Windows, installed via Setup.exe | `%APPDATA%\BarBoard\barboard.db` — however you start it (Start Menu, Desktop, or the exe itself) |
| Linux binary | Same folder as the `BarBoard` binary |
| `BARBOARD_DB` env var set | Exactly the path you set |

`barboard.db`, `.secret_key` and `barboard.log` always live together in the same folder.

BarBoard prints the database it is using when it starts (console banner, and `barboard.log`). If an installed `BarBoard.exe` finds another `barboard.db` next to itself, it says so and keeps using the `%APPDATA%` one. It never merges or moves databases by itself — to keep the other one, copy it over the one in use while BarBoard is stopped.

> `BARBOARD_DATA` is no longer used. If an old installer left it on your PC, the new installer removes it once; to remove it by hand: `[Environment]::SetEnvironmentVariable("BARBOARD_DATA", $null, "User")`.

**Backup** — copy `barboard.db` anywhere safe.
**Restore** — replace the file and restart.
**Wipe** — delete the file; a fresh database is created on next startup and you will be asked to set up the owner account again.

> `barboard.db` and `.secret_key` are in `.gitignore` and should never be committed.

---

### Forgot the owner password?

There is no email reset, so recovery is a command you run in a terminal on the computer that holds the data. It only works for **admin** accounts.

| How you run it | Command |
|---|---|
| `python app.py` | `python app.py --reset-password` |
| Portable exe | `BarBoard.exe --reset-password` (from the exe's folder) |
| Installed | `& "C:\Program Files\BarBoard\BarBoard.exe" --reset-password` |

1. The terminal asks for the **admin username**. Staff and manager accounts are refused.
2. A one-use page opens in your browser showing that username (not editable) with *New password* and *Confirm new password*.
3. After you submit, the page closes and the command exits. It also lifts a failed-login lockout and re-activates the account if it was suspended. Your data is not touched.

The page is served on `127.0.0.1` only, on a random port behind a secret one-time link, so other computers on the network cannot reach it. It expires after 10 minutes. It is exposed to the network **only** if you ask for it in the command: `--reset-password --host 0.0.0.0` (it prints a warning and the link). It uses the same database as that launch mode and prints the path first. All options are listed under [Command-line options](#command-line-options).

## Building from Source

### Windows

Double-click **`build_exe.bat`**. Output is a single file, `dist\BarBoard.exe`. Optionally install [NSIS](https://nsis.sourceforge.io/Download) first to also get a single `BarBoard_Setup.exe` installer.

### Linux

```bash
bash build_linux.sh
# output: dist/BarBoard
```

### Linux from Windows (WSL2)

```bash
# In Ubuntu (WSL) — clone into Linux home dir, not /mnt/c
cd ~
git clone https://github.com/techsociology/barboard.git && cd barboard
bash build_linux.sh
cp dist/BarBoard /mnt/c/Users/YourName/Desktop/
```

> Clone into `~`, not `/mnt/c/...` — Windows drives cause permission errors in WSL.

---

## Command-line options

**Starting BarBoard takes no options.** Run `python app.py`, `BarBoard.exe` or `./BarBoard` as is. The server's port is set with the `PORT` environment variable (see below), not a flag; any other flag you add is ignored. The packaged build (`BarBoard.exe` / `BarBoard`) always opens your browser on start; `python app.py` does not. To run without a browser window, just close it. The server keeps running in the console window until you press `Ctrl+C`.

Changing the port for one run:

| Shell | Command |
|---|---|
| Linux / macOS | `PORT=8080 python app.py` |
| Windows PowerShell | `$env:PORT = 8080; .\BarBoard.exe` |
| Windows cmd | `set PORT=8080 && BarBoard.exe` |

For the installed app, set `PORT` once as a Windows user environment variable (Start menu: *Edit environment variables for your account*), then restart BarBoard.

### `--reset-password`

Recovery tool for a forgotten admin password: see [Forgot the owner password?](#forgot-the-owner-password) for the steps. It runs **instead of** starting the server and accepts these options:

| Option | Default | What it does |
|---|---|---|
| `--host ADDRESS` | `127.0.0.1` | Address the one-use reset page listens on. Only this computer can open it by default. `--host 0.0.0.0` makes it reachable from other computers on the network (it prints a warning); anyone with the link can then set the password, once, within 10 minutes. |
| `--port N` | a random free port | Port for the reset page (`0`-`65535`). Use it if the random port is blocked by a firewall, or if you expose the page with `--host`. |
| `--no-browser` | off (browser opens) | Do not open a browser. The command only prints the link, which you open yourself: useful over SSH, on a headless machine, or when you want a different browser. |

Examples:

```
python app.py --reset-password --no-browser
python app.py --reset-password --host 0.0.0.0 --port 5051
BarBoard.exe --reset-password --no-browser
```

Exit code: `0` password changed, `1` cancelled, timed out, wrong username or no database found, `2` an option was not understood (the usage line is printed). The password is never printed.

---

## Environment Variables

| Variable | Default | |
|---|---|---|
| `SECRET_KEY` | Auto-generated `.secret_key` file | Set to keep sessions across restarts |
| `PORT` | `5050` | Port the server listens on, for `python app.py` and the packaged build (an invalid value falls back to `5050`) |
| `FORCE_HTTPS` | `0` | Set `1` when behind an HTTPS proxy |
| `ALLOW_REMOTE_SETUP` | `0` | Set `1` to allow first-time owner setup from another computer (default: localhost only) |
| `BARBOARD_DB` | see [Data & Backups](#data--backups) | Exact path of the database file (the key and log go in the same folder) |

---

## Payroll & Compliance Disclaimer

BarBoard estimates only — `regular hours × rate + OT hours × rate × multiplier`. It does **not** calculate tax withholdings, benefits, or jurisdiction-specific labour rules. Do not use these figures to issue paychecks without review by a qualified payroll provider.

**Overtime rule** (Settings → Payroll & Overtime, admin): overtime after *N* hours per Mon–Sun week (default 40), optionally also after *M* hours in one day (default off), paid at a multiplier (default 1.5×). The same rule drives the dashboard estimate, Hours Summary, payroll CSV, the Overtime column on the time clock pages and the schedule's overtime warning (weekly limit). Overtime always falls on the *last* hours worked in the week, a shift counts on the day it started, and shifts you did not schedule are ordinary time. Check what your local law requires; databases from older versions start with 40 h/week.

---

## Roles

| Role | Access |
|---|---|
| **admin** | Everything — users, settings, trusted devices, delete records, audit log |
| **manager** | Schedule, time records, reports, tips, writeups, approve requests |
| **staff** | Own time clock, schedule view, availability, swap & leave requests, claiming open shifts |

---

## Acknowledgements

| Project | Role |
|---|---|
| [Flask](https://flask.palletsprojects.com/) | Web framework |
| [Werkzeug](https://werkzeug.palletsprojects.com/) | WSGI utilities & password hashing |
| [Flask-WTF](https://flask-wtf.readthedocs.io/) | CSRF protection |
| [Flask-Talisman](https://github.com/GoogleCloudPlatform/flask-talisman) | Security headers |
| [Flask-Limiter](https://flask-limiter.readthedocs.io/) | Rate limiting |
| [Waitress](https://docs.pylonsproject.org/projects/waitress/) | Production WSGI server |
| [PyInstaller](https://pyinstaller.org/) | Standalone executables |
| [NSIS](https://nsis.sourceforge.io/) | Windows installer |

Built with assistance from [Claude](https://claude.ai) (Anthropic AI) ❤️ — see [CONTRIBUTING.md](CONTRIBUTING.md) to get involved.

---

## License

MIT — see [LICENSE](LICENSE).
