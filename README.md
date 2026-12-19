# URLClippr

A URL shortener API with click analytics built using Python, FastAPI, PostgreSQL, SQLAlchemy, and Alembic.

## Current Features

- Shorten valid HTTP/HTTPS URLs to unique 6-character alphanumeric codes (with collision retries and reserved route protection for `health`, `links`, `docs`, and `redoc`)
- Redirect short links via HTTP `302` while recording UTC click events
- Keep redirects working even if recording a click event fails
- Per-link analytics endpoint returning total clicks, last click timestamp, and daily click counts grouped by UTC date
- Alembic database migrations (with indexed `click_events.link_id` and `ON DELETE CASCADE` on link deletion)
- Integration test suite using isolated temporary PostgreSQL schemas

## Planned Features

- Geographic and device analytics (IP/country, user agent, referrer)
- Advanced link management (list, metadata, update, delete, custom aliases, expiration)
- Analytics enhancements (zero-filled daily series and date-range filters)

## Tech Stack

- Python 3.14
- FastAPI & Uvicorn
- PostgreSQL & psycopg 3
- SQLAlchemy 2 & Alembic
- Pydantic 2
- pytest & httpx

## Project Structure

```text
.
├── alembic/              # Migration environment and version scripts
├── alembic.ini           # Alembic config (reads DATABASE_URL via alembic/env.py)
├── database.py           # Engine, SessionLocal, Base, and get_db dependency
├── main.py               # FastAPI app, /health route, and router registration
├── models/
│   ├── click.py          # ClickEvent SQLAlchemy model (click_events table)
│   └── link.py           # Link SQLAlchemy model (links table)
├── routers/
│   ├── analytics.py      # GET /links/{short_code}/analytics
│   └── links.py          # POST /links and GET /{short_code}
├── schemas/
│   ├── analytics.py      # DailyClickCount and LinkAnalyticsResponse schemas
│   └── link.py           # LinkCreate and LinkResponse schemas
├── services/
│   ├── analytics.py      # Click summary and UTC daily aggregation queries
│   └── shortener.py      # Short code generation, lookup, creation, click logging
├── tests/
│   └── test_links.py     # Integration and regression tests
└── requirements.txt      # Direct Python dependencies
```

## Local Setup

1. **Create and activate a virtual environment, then install dependencies:**

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure `.env` in the project root:**

   ```env
   DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:PORT/DBNAME
   ```

3. **Run database migrations:**

   ```bash
   alembic upgrade head
   ```

   If you are adopting Alembic on an existing database originally created with `Base.metadata.create_all`:

   ```bash
   alembic stamp 0001_initial_tables
   alembic upgrade head
   ```

4. **Start the development server:**

   ```bash
   uvicorn main:app --reload
   ```

   Interactive API docs are available at `http://127.0.0.1:8000/docs`.

## API Endpoints

### `GET /health`

Returns server status.

```json
{ "status": "ok" }
```

### `POST /links`

Creates a short link (`201 Created`). Invalid URLs return `422`. If a unique short code cannot be generated after 5 attempts, returns `503`.

Request:

```json
{ "url": "https://example.com/some/path" }
```

Response:

```json
{
  "original_url": "https://example.com/some/path",
  "short_code": "Ab12Cd",
  "short_url": "http://127.0.0.1:8000/Ab12Cd"
}
```

### `GET /{short_code}`

Records a UTC click event and responds with `302 Found` redirecting to `original_url`. Returns `404` if the short code does not exist. If click logging fails with a `SQLAlchemyError`, the error is logged and the redirect still succeeds.

### `GET /links/{short_code}/analytics`

Returns click stats for a short link (`200 OK`), or `404` if not found. `clicks_over_time` only includes UTC dates that have at least one click.

```json
{
  "short_code": "Ab12Cd",
  "total_clicks": 3,
  "last_clicked_at": "2026-01-03T01:00:00Z",
  "clicks_over_time": [
    { "date": "2026-01-02", "count": 2 },
    { "date": "2026-01-03", "count": 1 }
  ]
}
```

## V2 Analytics

- **What V2 collects:**
  - `country`: 2-letter ISO code looked up from the local ip66 country-only GeoIP database (`region` and `city` are always `NULL`). Raw IPs are discarded at request time and never persisted.
  - `device`, `browser`, `os`: parsed by a lightweight hand-rolled User-Agent matcher (`services/visitor_parsing.py`).
  - `referrer`: `Referer` header truncated to 512 chars; `NULL` or empty values are bucketed as `"direct"`.
  - `visitor_hash`: daily-salted SHA-256 of `ip|user_agent|short_code|YYYY-MM-DD` (UTC). Unique visitors are privacy-preserving estimates, not exact people.
- **Known limitations:**
  - `region` and `city` are always `NULL` with the country-only GeoIP database.
  - `X-Forwarded-For` is client-spoofable unless running behind a trusted reverse proxy.
  - Bots and link previews are currently counted (bot filtering is planned for V3).
  - Unique visitors are counted per UTC day, not lifetime (the same visitor on two UTC days counts as 2).
- **GeoIP database setup:**
  - Download `ip66.mmdb` from `https://downloads.ip66.dev/db/ip66.mmdb` and save it to `geoip/GeoLite2-City.mmdb` (gitignored), or point `GEOIP_DB_PATH` to its location.
  - GeoIP data provided by [ip66.dev](https://ip66.dev) under CC BY 4.0.

## Database Migrations

- Apply migrations: `alembic upgrade head`
- Check for model/schema drift: `alembic check`
- Create a new migration after editing models:

  ```bash
  alembic revision --autogenerate -m "describe change"
  ```

## Running Tests

```bash
python -m pytest -v
```

Tests connect to the PostgreSQL instance configured in `DATABASE_URL`, create an isolated temporary schema (`test_<uuid>`) per test, and drop it afterward. Run them against a development or test database.

## Status

Under active development. Core shortening, redirection, click tracking, UTC daily analytics, and Alembic migrations are implemented; geographic/device analytics and link management endpoints are planned.
