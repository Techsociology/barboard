# Contributing to BarBoard

## Setup

```bash
git clone https://github.com/techsociology/barboard.git && cd barboard
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
FLASK_DEBUG=1 python app.py
```

The dev server hot-reloads on file changes. The SQLite DB is created automatically on first run.

## Project Layout

```
app.py          Flask routes and app config
database.py     All DB access (no ORM — plain sqlite3)
static/         CSS, JS, images
templates/      Jinja2 HTML templates
requirements.txt
```

## Conventions

**Backend**
- All DB queries live in `database.py`. Routes in `app.py` call DB functions — no raw SQL in routes.
- Use `get_conn()` for DB access (returns a `row_factory=sqlite3.Row` connection).
- New tables go in the `SCHEMA` string at the top of `database.py`. New columns go in the migration block inside `init_db()` using `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` style.
- Return plain `list[sqlite3.Row]` from DB functions — the templates handle display.

**Frontend**
- One CSS file: `static/style.css`. Add new classes at the bottom under a comment.
- Inline `<script>` blocks are fine for page-specific JS. Shared utilities go in `static/app.js`.
- No external CDN dependencies.

**Templates**
- All templates extend `base.html`.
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
