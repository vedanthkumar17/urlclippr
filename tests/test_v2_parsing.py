import os

import pytest

from services.visitor_parsing import DEFAULT_GEOIP_DB_PATH, lookup_geo, parse_user_agent


@pytest.mark.parametrize(
    ("user_agent", "expected"),
    [
        (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            {"device": "mobile", "os": "ios", "browser": "safari"},
        ),
        (
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
            {"device": "mobile", "os": "android", "browser": "chrome"},
        ),
        (
            "Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            {"device": "tablet", "os": "ios", "browser": "safari"},
        ),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            {"device": "desktop", "os": "windows", "browser": "chrome"},
        ),
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 14.4; rv:125.0) "
            "Gecko/20100101 Firefox/125.0",
            {"device": "desktop", "os": "macos", "browser": "firefox"},
        ),
        (
            "curl/8.5.0",
            {"device": "other", "os": None, "browser": "curl"},
        ),
        (
            "",
            {"device": "other", "os": None, "browser": None},
        ),
    ],
)
def test_parse_user_agent(user_agent, expected):
    assert parse_user_agent(user_agent) == expected


def test_lookup_geo_loopback_returns_all_none():
    assert lookup_geo("127.0.0.1") == {"country": None, "region": None, "city": None}


def test_lookup_geo_invalid_ip_returns_all_none():
    assert lookup_geo("not-an-ip") == {"country": None, "region": None, "city": None}


def test_lookup_geo_public_ip_when_db_present():
    db_path = os.getenv("GEOIP_DB_PATH", DEFAULT_GEOIP_DB_PATH)
    if not os.path.isfile(db_path):
        pytest.skip(f"GeoIP database not found at {db_path}")

    result = lookup_geo("8.8.8.8")
    assert result["country"] is not None
    assert len(result["country"]) == 2
    assert result["region"] is None
    assert result["city"] is None
