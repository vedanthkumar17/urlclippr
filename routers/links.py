import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database import get_db
from schemas.link import LinkCreate, LinkResponse
from services.shortener import (
    ShortCodeGenerationError,
    create_short_link,
    get_link_by_short_code,
    record_click,
)

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/links", response_model=LinkResponse, status_code=status.HTTP_201_CREATED)
def create_link(
    payload: LinkCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> LinkResponse:
    original_url = str(payload.url)

    try:
        link = create_short_link(db, original_url)
    except ShortCodeGenerationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    short_url = f"{str(request.base_url).rstrip('/')}/{link.short_code}"

    return LinkResponse(
        original_url=link.original_url,
        short_code=link.short_code,
        short_url=short_url,
    )


def _extract_request_metadata(request: Request) -> tuple[str, str, str | None]:
    # X-Forwarded-For is client-spoofable unless behind a trusted proxy.
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        ip = forwarded_for.split(",", 1)[0].strip()
    else:
        ip = ""
    if not ip and request.client is not None:
        ip = request.client.host

    user_agent = request.headers.get("user-agent", "")
    referrer = request.headers.get("referer")
    return ip, user_agent, referrer


@router.get("/{short_code}")
def redirect_to_original_url(
    short_code: str,
    request: Request,
    db: Session = Depends(get_db),
) -> RedirectResponse:
    link = get_link_by_short_code(db, short_code)

    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Short code not found.",
        )

    link_id = link.id
    link_short_code = link.short_code
    original_url = link.original_url

    ip = ""
    user_agent = ""
    referrer = None
    try:
        ip, user_agent, referrer = _extract_request_metadata(request)
    except Exception:
        logger.exception("Failed to capture request metadata for link_id=%s", link_id)

    try:
        record_click(
            db,
            link_id,
            short_code=link_short_code,
            ip=ip,
            user_agent=user_agent,
            referrer=referrer,
        )
    except SQLAlchemyError:
        logger.exception("Failed to record click for link_id=%s", link_id)

    return RedirectResponse(
        url=original_url,
        status_code=status.HTTP_302_FOUND,
    )
