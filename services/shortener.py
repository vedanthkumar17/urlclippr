import hashlib
import logging
import secrets
import string
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from models.click import ClickEvent
from models.link import Link
from services.visitor_parsing import lookup_geo, parse_user_agent

logger = logging.getLogger(__name__)

ALPHABET = string.ascii_letters + string.digits
MAX_CODE_ATTEMPTS = 5
RESERVED_SHORT_CODES = frozenset({"health", "links", "docs", "redoc"})
SHORT_CODE_INDEX_NAME = "ix_links_short_code"


class ShortCodeGenerationError(Exception):
    pass


def _is_short_code_collision(exc: IntegrityError) -> bool:
    orig = exc.orig
    if orig is None:
        return False

    sqlstate = getattr(orig, "sqlstate", None)
    diag = getattr(orig, "diag", None)
    constraint_name = getattr(diag, "constraint_name", None) if diag else None

    return sqlstate == "23505" and constraint_name == SHORT_CODE_INDEX_NAME


def generate_short_code() -> str:
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(6))
        if code.lower() not in RESERVED_SHORT_CODES:
            return code


def get_link_by_short_code(db: Session, short_code: str) -> Link | None:
    return db.scalar(select(Link).where(Link.short_code == short_code))


MAX_REFERRER_LENGTH = 512


def record_click(
    db: Session,
    link_id: int,
    short_code: str = "",
    ip: str | None = None,
    user_agent: str | None = None,
    referrer: str | None = None,
) -> ClickEvent:
    now = datetime.now(timezone.utc)
    day_utc = now.strftime("%Y-%m-%d")
    raw_visitor = f"{ip or ''}|{user_agent or ''}|{short_code}|{day_utc}"
    visitor_hash = hashlib.sha256(raw_visitor.encode("utf-8")).hexdigest()
    truncated_referrer = referrer[:MAX_REFERRER_LENGTH] if referrer is not None else None

    ua_info: dict[str, str | None] = {"device": None, "browser": None, "os": None}
    geo_info: dict[str, str | None] = {"country": None, "region": None, "city": None}
    try:
        ua_info = parse_user_agent(user_agent or "")
    except Exception:
        logger.exception("Failed to parse user agent for link_id=%s", link_id)

    try:
        geo_info = lookup_geo(ip or "")
    except Exception:
        logger.exception("Failed to look up geo info for link_id=%s", link_id)

    click_event = ClickEvent(
        link_id=link_id,
        clicked_at=now,
        country=geo_info.get("country"),
        region=geo_info.get("region"),
        city=geo_info.get("city"),
        device=ua_info.get("device"),
        browser=ua_info.get("browser"),
        os=ua_info.get("os"),
        referrer=truncated_referrer,
        visitor_hash=visitor_hash,
    )
    db.add(click_event)

    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise

    return click_event


def create_short_link(db: Session, original_url: str) -> Link:
    for _ in range(MAX_CODE_ATTEMPTS):
        short_code = generate_short_code()
        if short_code.lower() in RESERVED_SHORT_CODES:
            continue

        link = Link(
            short_code=short_code,
            original_url=original_url,
        )
        db.add(link)

        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            if _is_short_code_collision(exc):
                continue
            raise

        db.refresh(link)
        return link

    raise ShortCodeGenerationError("Could not generate a unique short code.")
