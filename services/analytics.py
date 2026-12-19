from datetime import date, datetime

from sqlalchemy import Date, cast, desc, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from models.click import ClickEvent

TOP_BREAKDOWN_LIMIT = 20


def get_click_summary(
    db: Session,
    link_id: int,
) -> tuple[int, datetime | None]:
    total_clicks, last_clicked_at = db.execute(
        select(
            func.count(ClickEvent.id),
            func.max(ClickEvent.clicked_at),
        ).where(ClickEvent.link_id == link_id)
    ).one()

    return total_clicks, last_clicked_at


def get_clicks_by_day(
    db: Session,
    link_id: int,
) -> list[tuple[date, int]]:
    click_day = cast(func.timezone("UTC", ClickEvent.clicked_at), Date)

    rows = db.execute(
        select(
            click_day.label("date"),
            func.count(ClickEvent.id).label("count"),
        )
        .where(ClickEvent.link_id == link_id)
        .group_by(click_day)
        .order_by(click_day)
    ).all()

    return [(row.date, row.count) for row in rows]


def _get_clicks_by_column(
    db: Session,
    link_id: int,
    column: InstrumentedAttribute[str | None],
    key: str,
) -> list[dict[str, str | int]]:
    clicks = func.count(ClickEvent.id).label("clicks")

    rows = db.execute(
        select(column.label(key), clicks)
        .where(ClickEvent.link_id == link_id, column.is_not(None))
        .group_by(column)
        .order_by(desc(clicks), column)
        .limit(TOP_BREAKDOWN_LIMIT)
    ).all()

    return [{key: row[0], "clicks": row.clicks} for row in rows]


def get_clicks_by_country(
    db: Session,
    link_id: int,
) -> list[dict[str, str | int]]:
    return _get_clicks_by_column(db, link_id, ClickEvent.country, "country")


def get_clicks_by_device(
    db: Session,
    link_id: int,
) -> list[dict[str, str | int]]:
    return _get_clicks_by_column(db, link_id, ClickEvent.device, "device")


def get_clicks_by_browser(
    db: Session,
    link_id: int,
) -> list[dict[str, str | int]]:
    return _get_clicks_by_column(db, link_id, ClickEvent.browser, "browser")


def get_clicks_by_os(
    db: Session,
    link_id: int,
) -> list[dict[str, str | int]]:
    return _get_clicks_by_column(db, link_id, ClickEvent.os, "os")


def get_clicks_by_referrer(
    db: Session,
    link_id: int,
) -> list[dict[str, str | int]]:
    referrer = func.coalesce(func.nullif(ClickEvent.referrer, ""), "direct").label(
        "referrer"
    )
    clicks = func.count(ClickEvent.id).label("clicks")

    rows = db.execute(
        select(referrer, clicks)
        .where(ClickEvent.link_id == link_id)
        .group_by(referrer)
        .order_by(desc(clicks), referrer)
        .limit(TOP_BREAKDOWN_LIMIT)
    ).all()

    return [{"referrer": row.referrer, "clicks": row.clicks} for row in rows]


def get_clicks_over_time(
    db: Session,
    link_id: int,
    start: date | None = None,
    end: date | None = None,
) -> list[dict[str, date | int]]:
    click_day = cast(func.timezone("UTC", ClickEvent.clicked_at), Date)
    clicks = func.count(ClickEvent.id).label("clicks")

    stmt = select(click_day.label("date"), clicks).where(ClickEvent.link_id == link_id)
    if start is not None:
        stmt = stmt.where(click_day >= start)
    if end is not None:
        stmt = stmt.where(click_day <= end)

    rows = db.execute(stmt.group_by(click_day).order_by(click_day)).all()
    return [{"date": row.date, "clicks": row.clicks} for row in rows]


def get_unique_visitors(
    db: Session,
    link_id: int,
    start: date | None = None,
    end: date | None = None,
) -> int:
    click_day = cast(func.timezone("UTC", ClickEvent.clicked_at), Date)

    stmt = select(func.count(func.distinct(ClickEvent.visitor_hash))).where(
        ClickEvent.link_id == link_id,
        ClickEvent.visitor_hash.is_not(None),
    )
    if start is not None:
        stmt = stmt.where(click_day >= start)
    if end is not None:
        stmt = stmt.where(click_day <= end)

    return db.scalar(stmt) or 0
