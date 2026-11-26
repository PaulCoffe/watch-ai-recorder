"""Bearer token authentication helpers."""

import hmac

from fastapi import Depends, HTTPException, Query, Request, status

from app.config import Settings, get_settings

AUTH_ERROR_DETAIL = "Invalid or missing bearer token"


def _extract_bearer_token(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return None
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _token_matches(provided: str | None, expected: str) -> bool:
    if not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


async def verify_bearer_token(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """Require valid Bearer token when API_TOKEN is configured."""
    expected = settings.api_token.strip()
    if not expected:
        return

    provided = _extract_bearer_token(request)
    if not _token_matches(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=AUTH_ERROR_DETAIL,
            headers={"WWW-Authenticate": "Bearer"},
        )


async def verify_audio_token(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    """Allow Bearer header or ?token= query param for HTML5 <audio> streaming."""
    expected = settings.api_token.strip()
    if not expected:
        return

    provided = _extract_bearer_token(request) or (token.strip() if token else None)
    if not _token_matches(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=AUTH_ERROR_DETAIL,
            headers={"WWW-Authenticate": "Bearer"},
        )
