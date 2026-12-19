from datetime import date, datetime

from pydantic import BaseModel


class DailyClickCount(BaseModel):
    date: date
    count: int


class CountryClickCount(BaseModel):
    country: str
    clicks: int


class DeviceClickCount(BaseModel):
    device: str
    clicks: int


class BrowserClickCount(BaseModel):
    browser: str
    clicks: int


class OsClickCount(BaseModel):
    os: str
    clicks: int


class ReferrerClickCount(BaseModel):
    referrer: str
    clicks: int


class LinkAnalyticsResponse(BaseModel):
    short_code: str
    total_clicks: int
    last_clicked_at: datetime | None
    clicks_over_time: list[DailyClickCount]
    unique_visitors: int
    clicks_by_country: list[CountryClickCount]
    clicks_by_device: list[DeviceClickCount]
    clicks_by_browser: list[BrowserClickCount]
    clicks_by_os: list[OsClickCount]
    clicks_by_referrer: list[ReferrerClickCount]
