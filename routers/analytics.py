from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database import get_db
from schemas.analytics import (
    BrowserClickCount,
    CountryClickCount,
    DailyClickCount,
    DeviceClickCount,
    LinkAnalyticsResponse,
    OsClickCount,
    ReferrerClickCount,
)
from services.analytics import (
    get_click_summary,
    get_clicks_by_browser,
    get_clicks_by_country,
    get_clicks_by_device,
    get_clicks_by_os,
    get_clicks_by_referrer,
    get_clicks_over_time,
    get_unique_visitors,
)
from services.shortener import get_link_by_short_code

router = APIRouter()


@router.get(
    "/links/{short_code}/analytics",
    response_model=LinkAnalyticsResponse,
)
def get_link_analytics(
    short_code: str,
    start: date | None = None,
    end: date | None = None,
    db: Session = Depends(get_db),
) -> LinkAnalyticsResponse:
    link = get_link_by_short_code(db, short_code)

    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Short code not found.",
        )

    total_clicks, last_clicked_at = get_click_summary(db, link.id)
    clicks_over_time = get_clicks_over_time(db, link.id, start=start, end=end)
    unique_visitors = get_unique_visitors(db, link.id, start=start, end=end)

    return LinkAnalyticsResponse(
        short_code=link.short_code,
        total_clicks=total_clicks,
        last_clicked_at=last_clicked_at,
        clicks_over_time=[
            DailyClickCount(date=item["date"], count=item["clicks"])
            for item in clicks_over_time
        ],
        unique_visitors=unique_visitors,
        clicks_by_country=[
            CountryClickCount(**item) for item in get_clicks_by_country(db, link.id)
        ],
        clicks_by_device=[
            DeviceClickCount(**item) for item in get_clicks_by_device(db, link.id)
        ],
        clicks_by_browser=[
            BrowserClickCount(**item) for item in get_clicks_by_browser(db, link.id)
        ],
        clicks_by_os=[
            OsClickCount(**item) for item in get_clicks_by_os(db, link.id)
        ],
        clicks_by_referrer=[
            ReferrerClickCount(**item) for item in get_clicks_by_referrer(db, link.id)
        ],
    )
