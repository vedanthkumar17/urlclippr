import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, inspect, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from database import Base, DATABASE_URL, engine, get_db
from main import app
from models.click import ClickEvent
from models.link import Link
from services import shortener


@pytest.fixture
def test_database():
    schema_name = f"test_{uuid.uuid4().hex}"

    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema_name}"'))

    test_engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        connect_args={
            "options": f"-csearch_path={schema_name} -c timezone=UTC",
        },
    )
    Base.metadata.create_all(bind=test_engine)
    TestSessionLocal = sessionmaker(
        bind=test_engine,
        autoflush=False,
        expire_on_commit=False,
    )

    try:
        yield TestSessionLocal
    finally:
        test_engine.dispose()
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))


@pytest.fixture
def client(test_database):
    def override_get_db():
        db = test_database()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_health():
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_link_persists_to_database(client, test_database):
    response = client.post(
        "/links",
        json={"url": "https://example.com/some/path"},
    )

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"original_url", "short_code", "short_url"}
    assert body["original_url"] == "https://example.com/some/path"
    assert len(body["short_code"]) == 6
    assert body["short_code"].isalnum()
    assert body["short_url"] == f"http://testserver/{body['short_code']}"

    with test_database() as db:
        link = db.scalar(select(Link).where(Link.short_code == body["short_code"]))

    assert link is not None
    assert link.original_url == body["original_url"]
    assert link.created_at.tzinfo is not None
    assert link.created_at.utcoffset() == timedelta(0)


def test_redirects_to_original_url(client):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/redirect-target"},
    )
    short_code = create_response.json()["short_code"]

    response = client.get(f"/{short_code}", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/redirect-target"


def test_unknown_short_code_returns_404(client):
    response = client.get("/doesnotexist", follow_redirects=False)

    assert response.status_code == 404
    assert response.json() == {"detail": "Short code not found."}


def test_valid_redirect_records_one_click_event(client, test_database):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/click-target"},
    )
    short_code = create_response.json()["short_code"]

    response = client.get(f"/{short_code}", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/click-target"

    with test_database() as db:
        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        clicks = db.scalars(select(ClickEvent).where(ClickEvent.link_id == link_id)).all()

    assert len(clicks) == 1
    assert clicks[0].link_id == link_id
    assert clicks[0].clicked_at.tzinfo is not None
    assert clicks[0].clicked_at.utcoffset() == timedelta(0)


def test_multiple_redirects_record_multiple_click_events(client, test_database):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/multiple-clicks"},
    )
    short_code = create_response.json()["short_code"]

    for _ in range(3):
        response = client.get(f"/{short_code}", follow_redirects=False)
        assert response.status_code == 302

    with test_database() as db:
        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        click_count = db.scalar(
            select(func.count())
            .select_from(ClickEvent)
            .where(ClickEvent.link_id == link_id)
        )

    assert click_count == 3


def test_invalid_short_code_records_no_click_event(client, test_database):
    response = client.get("/doesnotexist", follow_redirects=False)

    assert response.status_code == 404

    with test_database() as db:
        click_count = db.scalar(select(func.count()).select_from(ClickEvent))

    assert click_count == 0


def test_creating_link_records_no_click_event(client, test_database):
    response = client.post(
        "/links",
        json={"url": "https://example.com/no-click-on-create"},
    )

    assert response.status_code == 201

    with test_database() as db:
        click_count = db.scalar(select(func.count()).select_from(ClickEvent))

    assert click_count == 0


def test_redirect_still_works_when_click_recording_fails(
    client,
    test_database,
    monkeypatch,
):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/click-failure"},
    )
    short_code = create_response.json()["short_code"]

    def fail_to_record_click(db, link_id, **kwargs):
        raise SQLAlchemyError("simulated database failure")

    monkeypatch.setattr("routers.links.record_click", fail_to_record_click)

    response = client.get(f"/{short_code}", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/click-failure"

    with test_database() as db:
        click_count = db.scalar(select(func.count()).select_from(ClickEvent))

    assert click_count == 0


def test_invalid_url_is_rejected(client, test_database):
    response = client.post("/links", json={"url": "not-a-url"})

    assert response.status_code == 422

    with test_database() as db:
        link_count = db.scalar(select(func.count()).select_from(Link))

    assert link_count == 0


def test_short_codes_are_unique(client, test_database):
    short_codes = set()

    for index in range(25):
        response = client.post(
            "/links",
            json={"url": f"https://example.com/page/{index}"},
        )

        assert response.status_code == 201
        short_codes.add(response.json()["short_code"])

    assert len(short_codes) == 25

    with test_database() as db:
        link_count = db.scalar(select(func.count()).select_from(Link))

    assert link_count == 25


def test_short_code_collision_is_retried(client, test_database, monkeypatch):
    first_response = client.post(
        "/links",
        json={"url": "https://example.com/first"},
    )
    existing_code = first_response.json()["short_code"]
    replacement_code = "Z9z9Z9" if existing_code != "Z9z9Z9" else "Y8y8Y8"

    generated_codes = iter([existing_code, replacement_code])
    monkeypatch.setattr(shortener, "generate_short_code", lambda: next(generated_codes))

    response = client.post(
        "/links",
        json={"url": "https://example.com/second"},
    )

    assert response.status_code == 201
    assert response.json()["short_code"] == replacement_code

    with test_database() as db:
        links = db.scalars(select(Link).order_by(Link.id)).all()

    assert [link.short_code for link in links] == [existing_code, replacement_code]
    assert links[1].created_at.tzinfo is not None
    assert links[1].created_at <= datetime.now(timezone.utc)


def test_analytics_for_link_with_zero_clicks(client):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/no-analytics-yet"},
    )
    short_code = create_response.json()["short_code"]

    response = client.get(f"/links/{short_code}/analytics")

    assert response.status_code == 200
    assert response.json() == {
        "short_code": short_code,
        "total_clicks": 0,
        "last_clicked_at": None,
        "clicks_over_time": [],
        "unique_visitors": 0,
        "clicks_by_country": [],
        "clicks_by_device": [],
        "clicks_by_browser": [],
        "clicks_by_os": [],
        "clicks_by_referrer": [],
    }


def test_analytics_unknown_short_code_returns_404(client):
    response = client.get("/links/doesnotexist/analytics")

    assert response.status_code == 404
    assert response.json() == {"detail": "Short code not found."}


def test_analytics_counts_redirect_visits(client):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/analytics-visits"},
    )
    short_code = create_response.json()["short_code"]

    for _ in range(2):
        redirect_response = client.get(f"/{short_code}", follow_redirects=False)
        assert redirect_response.status_code == 302

    response = client.get(f"/links/{short_code}/analytics")

    assert response.status_code == 200
    body = response.json()
    assert body["short_code"] == short_code
    assert body["total_clicks"] == 2
    assert body["last_clicked_at"] is not None
    last_clicked_at = datetime.fromisoformat(
        body["last_clicked_at"].replace("Z", "+00:00")
    )
    assert last_clicked_at.utcoffset() == timedelta(0)
    assert sum(item["count"] for item in body["clicks_over_time"]) == 2


def test_analytics_groups_clicks_by_utc_day(client, test_database):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/analytics-days"},
    )
    short_code = create_response.json()["short_code"]

    with test_database() as db:
        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        db.add_all(
            [
                ClickEvent(
                    link_id=link_id,
                    clicked_at=datetime(2026, 1, 2, 20, 0, tzinfo=timezone.utc),
                ),
                ClickEvent(
                    link_id=link_id,
                    clicked_at=datetime(
                        2026,
                        1,
                        3,
                        4,
                        30,
                        tzinfo=timezone(timedelta(hours=5, minutes=30)),
                    ),
                ),
                ClickEvent(
                    link_id=link_id,
                    clicked_at=datetime(2026, 1, 3, 1, 0, tzinfo=timezone.utc),
                ),
            ]
        )
        db.commit()

    response = client.get(f"/links/{short_code}/analytics")

    assert response.status_code == 200
    body = response.json()
    assert body["total_clicks"] == 3
    assert body["clicks_over_time"] == [
        {"date": "2026-01-02", "count": 2},
        {"date": "2026-01-03", "count": 1},
    ]
    assert datetime.fromisoformat(
        body["last_clicked_at"].replace("Z", "+00:00")
    ) == datetime(2026, 1, 3, 1, 0, tzinfo=timezone.utc)


def test_reserved_short_code_is_skipped(client, monkeypatch):
    generated_codes = iter(["health", "Health", "Ab12Cd"])
    monkeypatch.setattr(shortener, "generate_short_code", lambda: next(generated_codes))

    response = client.post(
        "/links",
        json={"url": "https://example.com/not-health"},
    )

    assert response.status_code == 201
    assert response.json()["short_code"] == "Ab12Cd"


def test_non_collision_integrity_error_is_not_retried(test_database, monkeypatch):
    attempts = 0

    def fake_generate_short_code():
        nonlocal attempts
        attempts += 1
        return f"Code{attempts:02d}"

    monkeypatch.setattr(shortener, "generate_short_code", fake_generate_short_code)

    with test_database() as db:
        with pytest.raises(IntegrityError):
            shortener.create_short_link(db, None)

    assert attempts == 1


def test_click_events_link_id_is_indexed_and_cascades_on_delete(client, test_database):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/cascade-test"},
    )
    short_code = create_response.json()["short_code"]

    redirect_response = client.get(f"/{short_code}", follow_redirects=False)
    assert redirect_response.status_code == 302

    with test_database() as db:
        inspector = inspect(db.get_bind())
        indexed_columns = [idx["column_names"] for idx in inspector.get_indexes("click_events")]
        assert ["link_id"] in indexed_columns

        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        db.execute(delete(Link).where(Link.id == link_id))
        db.commit()

        remaining_clicks = db.scalar(
            select(func.count())
            .select_from(ClickEvent)
            .where(ClickEvent.link_id == link_id)
        )

    assert remaining_clicks == 0


def test_click_event_analytics_fields_round_trip_and_nullable(test_database):
    with test_database() as db:
        link = Link(short_code="V2Test", original_url="https://example.com/v2")
        db.add(link)
        db.flush()

        populated = ClickEvent(
            link_id=link.id,
            country="IN",
            region="Karnataka",
            city="Bengaluru",
            device="mobile",
            browser="Chrome",
            os="Android",
            referrer="https://example.org/ref",
            visitor_hash="a" * 64,
        )
        empty = ClickEvent(link_id=link.id)
        db.add_all([populated, empty])
        db.commit()

        events = db.scalars(
            select(ClickEvent)
            .where(ClickEvent.link_id == link.id)
            .order_by(ClickEvent.id)
        ).all()

    assert len(events) == 2

    saved_populated, saved_empty = events
    assert saved_populated.country == "IN"
    assert saved_populated.region == "Karnataka"
    assert saved_populated.city == "Bengaluru"
    assert saved_populated.device == "mobile"
    assert saved_populated.browser == "Chrome"
    assert saved_populated.os == "Android"
    assert saved_populated.referrer == "https://example.org/ref"
    assert saved_populated.visitor_hash == "a" * 64

    assert saved_empty.country is None
    assert saved_empty.region is None
    assert saved_empty.city is None
    assert saved_empty.device is None
    assert saved_empty.browser is None
    assert saved_empty.os is None
    assert saved_empty.referrer is None
    assert saved_empty.visitor_hash is None


def test_redirect_captures_referrer_and_visitor_hash(client, test_database):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/meta-target"},
    )
    short_code = create_response.json()["short_code"]
    spoofed_ip = "203.0.113.10"
    user_agent = "CustomAgent/1.0"
    long_referrer = "https://referrer.example/" + ("x" * 600)

    response = client.get(
        f"/{short_code}",
        headers={
            "X-Forwarded-For": f"{spoofed_ip}, 10.0.0.1",
            "User-Agent": user_agent,
            "Referer": long_referrer,
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/meta-target"

    with test_database() as db:
        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        click = db.scalar(select(ClickEvent).where(ClickEvent.link_id == link_id))

    assert click is not None
    expected_day = click.clicked_at.astimezone(timezone.utc).strftime("%Y-%m-%d")
    expected_hash = hashlib.sha256(
        f"{spoofed_ip}|{user_agent}|{short_code}|{expected_day}".encode("utf-8")
    ).hexdigest()

    assert click.referrer == long_referrer[:512]
    assert len(click.referrer) == 512
    assert click.visitor_hash == expected_hash
    assert click.country is None
    assert click.region is None
    assert click.city is None
    assert click.device == "other"
    assert click.browser is None
    assert click.os is None


def test_same_day_same_ip_and_ua_produce_same_visitor_hash(client, test_database):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/same-visitor"},
    )
    short_code = create_response.json()["short_code"]
    headers = {"X-Forwarded-For": "198.51.100.5", "User-Agent": "BrowserA/1.0"}

    for _ in range(2):
        response = client.get(f"/{short_code}", headers=headers, follow_redirects=False)
        assert response.status_code == 302

    with test_database() as db:
        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        clicks = db.scalars(
            select(ClickEvent)
            .where(ClickEvent.link_id == link_id)
            .order_by(ClickEvent.id)
        ).all()

    assert len(clicks) == 2
    assert clicks[0].visitor_hash is not None
    assert clicks[0].visitor_hash == clicks[1].visitor_hash


def test_different_user_agent_produces_different_visitor_hash(client, test_database):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/diff-ua"},
    )
    short_code = create_response.json()["short_code"]

    first = client.get(
        f"/{short_code}",
        headers={"X-Forwarded-For": "198.51.100.5", "User-Agent": "BrowserA/1.0"},
        follow_redirects=False,
    )
    second = client.get(
        f"/{short_code}",
        headers={"X-Forwarded-For": "198.51.100.5", "User-Agent": "BrowserB/2.0"},
        follow_redirects=False,
    )
    assert first.status_code == 302
    assert second.status_code == 302

    with test_database() as db:
        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        clicks = db.scalars(
            select(ClickEvent)
            .where(ClickEvent.link_id == link_id)
            .order_by(ClickEvent.id)
        ).all()

    assert len(clicks) == 2
    assert clicks[0].visitor_hash != clicks[1].visitor_hash


def test_redirect_still_works_when_metadata_capture_fails(client, test_database, monkeypatch):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/meta-failure"},
    )
    short_code = create_response.json()["short_code"]

    def fail_metadata(request):
        raise RuntimeError("boom")

    monkeypatch.setattr("routers.links._extract_request_metadata", fail_metadata)

    response = client.get(f"/{short_code}", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/meta-failure"

    with test_database() as db:
        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        click = db.scalar(select(ClickEvent).where(ClickEvent.link_id == link_id))

    assert click is not None
    assert click.referrer is None
    assert click.visitor_hash is not None


def test_redirect_parses_user_agent_and_geo(client, test_database):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/parsed-target"},
    )
    short_code = create_response.json()["short_code"]
    iphone_ua = (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    )

    response = client.get(
        f"/{short_code}",
        headers={
            "User-Agent": iphone_ua,
            "X-Forwarded-For": "8.8.8.8",
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/parsed-target"

    with test_database() as db:
        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        click = db.scalar(select(ClickEvent).where(ClickEvent.link_id == link_id))

    assert click is not None
    assert click.device == "mobile"
    assert click.browser == "safari"
    assert click.os == "ios"
    assert click.country == "US"
    assert click.region is None
    assert click.city is None


def test_redirect_with_empty_ua_and_no_ip(client, test_database):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/empty-ua"},
    )
    short_code = create_response.json()["short_code"]

    response = client.get(
        f"/{short_code}",
        headers={"User-Agent": ""},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/empty-ua"

    with test_database() as db:
        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        click = db.scalar(select(ClickEvent).where(ClickEvent.link_id == link_id))

    assert click is not None
    assert click.device == "other"
    assert click.browser is None
    assert click.os is None
    assert click.country is None
    assert click.region is None
    assert click.city is None


def test_redirect_still_records_click_when_ua_parser_fails(
    client,
    test_database,
    monkeypatch,
):
    create_response = client.post(
        "/links",
        json={"url": "https://example.com/ua-failure"},
    )
    short_code = create_response.json()["short_code"]

    def fail_parse_ua(user_agent):
        raise RuntimeError("ua parse boom")

    monkeypatch.setattr(shortener, "parse_user_agent", fail_parse_ua)

    response = client.get(
        f"/{short_code}",
        headers={"User-Agent": "BrokenAgent/1.0"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/ua-failure"

    with test_database() as db:
        link_id = db.scalar(select(Link.id).where(Link.short_code == short_code))
        click = db.scalar(select(ClickEvent).where(ClickEvent.link_id == link_id))

    assert click is not None
    assert click.device is None
    assert click.browser is None
    assert click.os is None
