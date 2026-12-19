import ipaddress
import os
import re
from functools import lru_cache

import geoip2.database
import geoip2.errors

DEFAULT_GEOIP_DB_PATH = "geoip/GeoLite2-City.mmdb"

_EMPTY_GEO: dict[str, str | None] = {"country": None, "region": None, "city": None}
_ANDROID_WEBVIEW_RE = re.compile(r";\s*wv\)|version/\d+\.\d+.*chrome/")

_BROWSER_MATCHERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("edge", ("edg/", "edge/", "edga/", "edgios/")),
    ("opera", ("opr/", "opera")),
    ("samsung", ("samsungbrowser/",)),
    ("chrome", ("crios/", "chrome/")),
    ("firefox", ("fxios/", "firefox/")),
    ("curl", ("curl/",)),
    ("python-requests", ("python-requests/",)),
    ("safari", ("safari/",)),
)

_OS_MATCHERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ios", ("iphone", "ipad", "ipod")),
    ("android", ("android",)),
    ("windows", ("windows",)),
    ("macos", ("mac os x", "macintosh")),
    ("linux", ("linux", "x11")),
)


def parse_user_agent(user_agent: str) -> dict[str, str | None]:
    if not user_agent or not user_agent.strip():
        return {"device": "other", "browser": None, "os": None}

    ua = user_agent.lower()

    os_name = next(
        (name for name, tokens in _OS_MATCHERS if any(t in ua for t in tokens)),
        None,
    )

    if "ipad" in ua or "tablet" in ua or ("android" in ua and "mobile" not in ua):
        device = "tablet"
    elif (
        any(t in ua for t in ("iphone", "ipod", "windows phone", "blackberry", "iemobile", "opera mini"))
        or ("android" in ua and "mobile" in ua)
        or "mobile" in ua
    ):
        device = "mobile"
    elif os_name in {"windows", "macos", "linux"}:
        device = "desktop"
    else:
        device = "other"

    if "android" in ua and _ANDROID_WEBVIEW_RE.search(ua):
        browser = "android webview"
    else:
        browser = next(
            (name for name, tokens in _BROWSER_MATCHERS if any(t in ua for t in tokens)),
            None,
        )

    return {"device": device, "browser": browser, "os": os_name}


@lru_cache(maxsize=1)
def _load_geoip_reader(db_path: str) -> geoip2.database.Reader | None:
    if not db_path or not os.path.isfile(db_path):
        return None
    try:
        return geoip2.database.Reader(db_path)
    except Exception:
        return None


def lookup_geo(ip: str) -> dict[str, str | None]:
    if not ip or not ip.strip():
        return dict(_EMPTY_GEO)

    try:
        address = ipaddress.ip_address(ip.strip())
    except ValueError:
        return dict(_EMPTY_GEO)

    if not address.is_global:
        return dict(_EMPTY_GEO)

    db_path = os.getenv("GEOIP_DB_PATH", DEFAULT_GEOIP_DB_PATH)
    reader = _load_geoip_reader(db_path)
    if reader is None:
        return dict(_EMPTY_GEO)

    try:
        response = reader.country(str(address))
    except (geoip2.errors.AddressNotFoundError, OSError, ValueError):
        return dict(_EMPTY_GEO)

    return {
        "country": response.country.iso_code,
        "region": None,
        "city": None,
    }
