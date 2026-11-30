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
.github/workflows/  CI build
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

## Pull Requests

- One logical change per PR.
- Test the happy path and at least one error case manually.
- Don't add new Python dependencies without a good reason — keep `requirements.txt` lean.
