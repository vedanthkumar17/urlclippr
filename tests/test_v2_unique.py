import uuid
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from database import Base, DATABASE_URL, engine, get_db
from main import app
from models.click import ClickEvent
from models.link import Link
from services import shortener
from services.analytics import get_unique_visitors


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


def _create_link(db, short_code: str = "Uniq01") -> Link:
    link = Link(short_code=short_code, original_url=f"https://example.com/{short_code}")
    db.add(link)
    db.flush()
    return link


def _freeze_utc(monkeypatch, moment: datetime) -> None:
    class _FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment if tz is None else moment.astimezone(tz)

    monkeypatch.setattr(shortener, "datetime", _FrozenDateTime)


def test_same_ip_and_ua_same_utc_day_counts_one_unique_visitor(
    test_database, monkeypatch
):
    _freeze_utc(monkeypatch, datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc))

    with test_database() as db:
        link = _create_link(db, "UniqD1")
        shortener.record_click(
            db, link.id, short_code=link.short_code, ip="203.0.113.1", user_agent="UA/1.0"
        )
        shortener.record_click(
            db, link.id, short_code=link.short_code, ip="203.0.113.1", user_agent="UA/1.0"
        )

        assert get_unique_visitors(db, link.id) == 1


def test_same_ip_and_ua_across_two_utc_days_counts_two_unique_visitors(
    test_database, monkeypatch
):
    # Daily-salted hash design: visitor_hash includes YYYY-MM-DD (UTC), so the
    # same IP+UA returning on a different UTC day is intentionally counted as a
    # separate daily unique visitor (privacy-preserving, not lifetime tracking).
    with test_database() as db:
        link = _create_link(db, "UniqD2")

        _freeze_utc(monkeypatch, datetime(2026, 2, 1, 23, 59, tzinfo=timezone.utc))
        shortener.record_click(
            db, link.id, short_code=link.short_code, ip="203.0.113.1", user_agent="UA/1.0"
        )

        _freeze_utc(monkeypatch, datetime(2026, 2, 2, 0, 1, tzinfo=timezone.utc))
        shortener.record_click(
            db, link.id, short_code=link.short_code, ip="203.0.113.1", user_agent="UA/1.0"
        )

        assert get_unique_visitors(db, link.id) == 2


def test_same_ip_different_ua_same_day_counts_two_unique_visitors(
    test_database, monkeypatch
):
    _freeze_utc(monkeypatch, datetime(2026, 2, 1, 12, 0, tzinfo=timezone.utc))

    with test_database() as db:
        link = _create_link(db, "UniqUA")
        shortener.record_click(
            db, link.id, short_code=link.short_code, ip="203.0.113.1", user_agent="UA/1.0"
        )
        shortener.record_click(
            db, link.id, short_code=link.short_code, ip="203.0.113.1", user_agent="UA/2.0"
        )

        assert get_unique_visitors(db, link.id) == 2


def test_null_visitor_hash_clicks_are_not_counted(test_database):
    with test_database() as db:
        link = _create_link(db, "UniqNu")
        db.add_all(
            [
                ClickEvent(link_id=link.id, visitor_hash=None),
                ClickEvent(link_id=link.id, visitor_hash=None),
                ClickEvent(link_id=link.id, visitor_hash="known-hash"),
            ]
        )
        db.commit()

        assert get_unique_visitors(db, link.id) == 1


def test_date_range_inclusive_narrows_unique_visitors(test_database):
    with test_database() as db:
        link = _create_link(db, "UniqRg")
        db.add_all(
            [
                ClickEvent(
                    link_id=link.id,
                    clicked_at=datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc),
                    visitor_hash="h1",
                ),
                ClickEvent(
                    link_id=link.id,
                    clicked_at=datetime(2026, 2, 2, 0, 0, tzinfo=timezone.utc),
                    visitor_hash="h2",
                ),
                ClickEvent(
                    link_id=link.id,
                    clicked_at=datetime(2026, 2, 3, 23, 59, 59, tzinfo=timezone.utc),
                    visitor_hash="h3",
                ),
                ClickEvent(
                    link_id=link.id,
                    clicked_at=datetime(2026, 2, 4, 0, 0, tzinfo=timezone.utc),
                    visitor_hash="h4",
                ),
            ]
        )
        db.commit()

        assert (
            get_unique_visitors(
                db, link.id, start=date(2026, 2, 2), end=date(2026, 2, 3)
            )
            == 2
        )
        assert (
            get_unique_visitors(
                db, link.id, start=date(2026, 2, 3), end=date(2026, 2, 3)
            )
            == 1
        )


def test_endpoint_unique_visitors_matches_service(client, test_database, monkeypatch):
    with test_database() as db:
        link = _create_link(db, "UniqEp")

        _freeze_utc(monkeypatch, datetime(2026, 2, 1, 9, 0, tzinfo=timezone.utc))
        shortener.record_click(
            db, link.id, short_code=link.short_code, ip="203.0.113.10", user_agent="UA/1.0"
        )
        shortener.record_click(
            db, link.id, short_code=link.short_code, ip="203.0.113.10", user_agent="UA/1.0"
        )

        _freeze_utc(monkeypatch, datetime(2026, 2, 2, 9, 0, tzinfo=timezone.utc))
        shortener.record_click(
            db, link.id, short_code=link.short_code, ip="203.0.113.10", user_agent="UA/1.0"
        )
        db.add(
            ClickEvent(
                link_id=link.id,
                clicked_at=datetime(2026, 2, 2, 10, 0, tzinfo=timezone.utc),
                visitor_hash=None,
            )
        )
        db.commit()

        expected_all = get_unique_visitors(db, link.id)
        expected_range = get_unique_visitors(
            db, link.id, start=date(2026, 2, 2), end=date(2026, 2, 2)
        )

    assert expected_all == 2
    assert expected_range == 1

    all_response = client.get("/links/UniqEp/analytics")
    assert all_response.status_code == 200
    assert all_response.json()["unique_visitors"] == expected_all

    range_response = client.get(
        "/links/UniqEp/analytics",
        params={"start": "2026-02-02", "end": "2026-02-02"},
    )
    assert range_response.status_code == 200
    assert range_response.json()["unique_visitors"] == expected_range
