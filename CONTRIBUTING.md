# Contributing to BarBoard

## Setup

```bash
git clone https://github.com/techsociology/barboard.git && cd barboard
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

`python app.py` starts Flask's dev server in debug mode (set in the last line of `app.py`), so it hot-reloads on file changes. The SQLite DB is created automatically on first run.

## Project Layout

```
app.py          Flask routes and app config
database.py     All DB access (no ORM — plain sqlite3)
launcher.py     Entry point for the packaged builds (Waitress, opens the browser)
cli.py          Command-line recovery tools (`--reset-password`); runs without starting the server
static/         CSS and JS
templates/      Jinja2 HTML templates
images/         README screenshots
requirements.txt
BarBoard.spec, build_exe.bat, build_linux.sh, BarBoard_installer.nsi
                PyInstaller / NSIS packaging
.github/workflows/  CI: tests.yml (runs the tests on every push), barboard-build.yml (release build)
tests/          Automated tests (one script per area) + run_all.py
```

## Conventions

**Backend**
- DB queries belong in `database.py`; routes in `app.py` should call DB functions. A few older routes still run SQL directly — don't add more, and move them into `database.py` when you touch them.
- Use `get_conn()` for DB access (returns a `row_factory=sqlite3.Row` connection).
- New tables go in the `SCHEMA` string at the top of `database.py`. New columns go in the migration block inside `init_db()`: read the existing columns with `PRAGMA table_info(<table>)` and run `ALTER TABLE ... ADD COLUMN` only if the column is missing (SQLite has no `IF NOT EXISTS` for columns). To retire a column, stop reading and writing it and drop it from `SCHEMA`; leave existing databases alone, since SQLite makes dropping columns awkward.
- Return `sqlite3.Row` objects, or plain dicts where a function builds a structure — the templates handle display.

**Frontend**
- One CSS file: `static/style.css`. Add new classes at the bottom under a comment. When you remove markup, remove the CSS that only it used. Note that `flash-*` and `badge--*` classes are built dynamically in templates, so a plain search for the full class name won't find them.
- Inline `<script>` blocks are fine for page-specific JS. Shared utilities go in `static/app.js`.
- No external CDN dependencies.

**Templates**
- Templates extend `base.html`, except the standalone pages `login.html` and `schedule_print.html`.
- Use `{{ url_for('route_name') }}` — never hardcode paths.
- Flash messages use categories: `success`, `error`, `warning`, `info`.

## Adding a Feature

1. Add DB table/column to `SCHEMA` and migration block.
2. Write DB functions in `database.py`.
3. Add route(s) in `app.py`.
4. Create or update the template.
5. Add nav link in `base.html` if it's a top-level page.
6. Update `README.md` if user-facing behaviour changes.
7. If the change edits money, accounts, settings or approvals, record it with `audit("area.verb", "readable summary", ...)` in the route (see `/audit-log`). Log only what really changed and never a password or PIN.
8. Add a test in `tests/` (see below).

## Tests

```
python tests/run_all.py            # everything (~20 s)
python tests/run_all.py overtime   # only files with "overtime" in the name
python tests/run_all.py -v         # also print every check
python tests/test_openshifts.py    # one file, on its own
```

- Every test file uses its own temporary database, so your real data is never touched.
- Each file prints `PASS`/`FAIL` per check and ends with `N/N passed`; the runner exits non-zero if anything fails.
- GitHub Actions runs the same command on every push and pull request (`.github/workflows/tests.yml`). A red cross on a commit means a test failed: open the run and read the failing file's output.
- The same workflow also builds the real executable on Linux and Windows (using `build_linux.sh` / `build_exe.bat`) and starts it with `tests/smoke_binary.py`: first-run setup, main pages, `--reset-password`. On Windows it also compiles the NSIS installer. To try it locally after a build: `python tests/smoke_binary.py dist/BarBoard` (or `dist\\BarBoard.exe`).
- When you fix a bug, add a check that fails without the fix. Test files copy the `ck(label, condition)` helper at the top of `tests/test_openshifts.py`.
- Two tests (`test_drafts`, `test_leave_free`) also try an old-schema database at `/tmp/old.db` if one exists, to check migrations; they skip that part otherwise.

## Pull Requests

- One logical change per PR.
- Run `python tests/run_all.py` and make sure CI is green; test the happy path and at least one error case manually too.
- Don't add new Python dependencies without a good reason — keep `requirements.txt` lean.
