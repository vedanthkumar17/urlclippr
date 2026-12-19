import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from database import Base, DATABASE_URL, engine
from models.click import ClickEvent
from models.link import Link
from services.analytics import (
    get_clicks_by_browser,
    get_clicks_by_country,
    get_clicks_by_device,
    get_clicks_by_os,
    get_clicks_by_referrer,
    get_clicks_over_time,
    get_unique_visitors,
)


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


def _create_link(db, short_code: str = "Anl001") -> Link:
    link = Link(short_code=short_code, original_url=f"https://example.com/{short_code}")
    db.add(link)
    db.flush()
    return link


def test_empty_link_returns_empty_breakdowns_and_zero_uniques(test_database):
    with test_database() as db:
        link = _create_link(db, "Empty1")
        db.commit()

        assert get_clicks_by_country(db, link.id) == []
        assert get_clicks_by_device(db, link.id) == []
        assert get_clicks_by_browser(db, link.id) == []
        assert get_clicks_by_os(db, link.id) == []
        assert get_clicks_by_referrer(db, link.id) == []
        assert get_clicks_over_time(db, link.id) == []
        assert get_unique_visitors(db, link.id) == 0


def test_breakdown_queries_ordering_and_null_handling(test_database):
    with test_database() as db:
        link = _create_link(db, "Brk001")
        other_link = _create_link(db, "Other1")

        db.add_all(
            [
                ClickEvent(
                    link_id=link.id,
                    country="US",
                    device="mobile",
                    browser="safari",
                    os="ios",
                    referrer="https://news.ycombinator.com/",
                    visitor_hash="h1",
                ),
                ClickEvent(
                    link_id=link.id,
                    country="US",
                    device="mobile",
                    browser="chrome",
                    os="android",
                    referrer="https://news.ycombinator.com/",
                    visitor_hash="h1",
                ),
                ClickEvent(
                    link_id=link.id,
                    country="US",
                    device="desktop",
                    browser="chrome",
                    os="windows",
                    referrer=None,
                    visitor_hash="h2",
                ),
                ClickEvent(
                    link_id=link.id,
                    country="IN",
                    device="desktop",
                    browser="chrome",
                    os="windows",
                    referrer="",
                    visitor_hash="h2",
                ),
                ClickEvent(
                    link_id=link.id,
                    country=None,
                    device=None,
                    browser=None,
                    os=None,
                    referrer="https://example.org",
                    visitor_hash=None,
                ),
                # Unrelated link should not leak into counts
                ClickEvent(
                    link_id=other_link.id,
                    country="DE",
                    device="tablet",
                    browser="firefox",
                    os="linux",
                    referrer="https://other.example",
                    visitor_hash="h9",
                ),
            ]
        )
        db.commit()

        assert get_clicks_by_country(db, link.id) == [
            {"country": "US", "clicks": 3},
            {"country": "IN", "clicks": 1},
        ]
        assert get_clicks_by_device(db, link.id) == [
            {"device": "desktop", "clicks": 2},
            {"device": "mobile", "clicks": 2},
        ]
        assert get_clicks_by_browser(db, link.id) == [
            {"browser": "chrome", "clicks": 3},
            {"browser": "safari", "clicks": 1},
        ]
        assert get_clicks_by_os(db, link.id) == [
            {"os": "windows", "clicks": 2},
            {"os": "android", "clicks": 1},
            {"os": "ios", "clicks": 1},
        ]
        assert get_clicks_by_referrer(db, link.id) == [
            {"referrer": "direct", "clicks": 2},
            {"referrer": "https://news.ycombinator.com/", "clicks": 2},
            {"referrer": "https://example.org", "clicks": 1},
        ]
        assert get_unique_visitors(db, link.id) == 2


def test_breakdown_queries_limit_to_top_20(test_database):
    with test_database() as db:
        link = _create_link(db, "Top20A")
        codes = [f"{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(25)]

        for idx, code in enumerate(codes):
            # Give later codes more clicks so ordering clearly verifies top-20.
            for _ in range(idx + 1):
                db.add(ClickEvent(link_id=link.id, country=code))
        db.commit()

        rows = get_clicks_by_country(db, link.id)

        assert len(rows) == 20
        assert rows[0] == {"country": codes[-1], "clicks": 25}
        assert rows[-1] == {"country": codes[5], "clicks": 6}


def test_clicks_over_time_and_unique_visitors_utc_date_filters(test_database):
    with test_database() as db:
        link = _create_link(db, "Time01")
        db.add_all(
            [
                ClickEvent(
                    link_id=link.id,
                    clicked_at=datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
                    visitor_hash="u1",
                ),
                ClickEvent(
                    link_id=link.id,
                    clicked_at=datetime(2026, 1, 2, 20, 0, tzinfo=timezone.utc),
                    visitor_hash="u1",
                ),
                ClickEvent(
                    link_id=link.id,
                    clicked_at=datetime(
                        2026,
                        1,
                        3,
                        4,
                        30,
                        tzinfo=timezone(timedelta(hours=5, minutes=30)),
                    ),  # 2026-01-02T23:00Z
                    visitor_hash="u2",
                ),
                ClickEvent(
                    link_id=link.id,
                    clicked_at=datetime(2026, 1, 3, 1, 0, tzinfo=timezone.utc),
                    visitor_hash=None,
                ),
                ClickEvent(
                    link_id=link.id,
                    clicked_at=datetime(2026, 1, 4, 9, 0, tzinfo=timezone.utc),
                    visitor_hash="u3",
                ),
            ]
        )
        db.commit()

        assert get_clicks_over_time(db, link.id) == [
            {"date": date(2026, 1, 1), "clicks": 1},
            {"date": date(2026, 1, 2), "clicks": 2},
            {"date": date(2026, 1, 3), "clicks": 1},
            {"date": date(2026, 1, 4), "clicks": 1},
        ]
        assert get_clicks_over_time(
            db, link.id, start=date(2026, 1, 2), end=date(2026, 1, 3)
        ) == [
            {"date": date(2026, 1, 2), "clicks": 2},
            {"date": date(2026, 1, 3), "clicks": 1},
        ]
        assert get_clicks_over_time(db, link.id, start=date(2026, 1, 3)) == [
            {"date": date(2026, 1, 3), "clicks": 1},
            {"date": date(2026, 1, 4), "clicks": 1},
        ]
        assert get_clicks_over_time(db, link.id, end=date(2026, 1, 2)) == [
            {"date": date(2026, 1, 1), "clicks": 1},
            {"date": date(2026, 1, 2), "clicks": 2},
        ]

        assert get_unique_visitors(db, link.id) == 3
        assert (
            get_unique_visitors(
                db, link.id, start=date(2026, 1, 2), end=date(2026, 1, 3)
            )
            == 2
        )
        assert (
            get_unique_visitors(
                db, link.id, start=date(2026, 1, 3), end=date(2026, 1, 3)
            )
            == 0
        )
