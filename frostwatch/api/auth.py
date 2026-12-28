"""Optional access token for the API.

With ``auth_token`` set, every ``/api`` request must prove it knows the token,
either with an ``Authorization: Bearer <token>`` header (scripts, CI) or with
the session cookie that ``POST /api/auth/login`` sets (the browser UI). Without
a token the API stays open, as before, and ``frostwatch serve`` warns when it
listens beyond localhost.

The cookie holds an HMAC of the token, never the token itself, so changing the
token signs every browser out.
"""

from __future__ import annotations

import hashlib
import hmac
from http.cookies import SimpleCookie

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from frostwatch.api.limiter import limiter
from frostwatch.api.read_only import is_read_only

COOKIE_NAME = "frostwatch_session"
COOKIE_MAX_AGE = 30 * 24 * 3600  # 30 days

# Reachable without a token: signing in, and the container health check.
PUBLIC_PATHS = ("/api/auth/", "/api/health")


def session_value(token: str) -> str:
    return hmac.new(token.encode(), b"frostwatch-session-v1", hashlib.sha256).hexdigest()


def _token(request_or_scope_app) -> str:
    config = getattr(request_or_scope_app.state, "config", None)
    if config is None:
        return ""
    return str(config.auth_token.get_secret_value())


def is_authorized(token: str, headers: dict[str, str]) -> bool:
    """True when the request carries the token (header) or a valid session cookie."""
    if not token:
        return True
    auth = headers.get("authorization", "")
    if auth[:7].lower() == "bearer " and hmac.compare_digest(auth[7:].strip(), token):
        return True
    raw_cookie = headers.get("cookie", "")
    if raw_cookie:
        jar: SimpleCookie = SimpleCookie()
        try:
            jar.load(raw_cookie)
        except Exception:
            return False
        morsel = jar.get(COOKIE_NAME)
        if morsel is not None and hmac.compare_digest(morsel.value, session_value(token)):
            return True
    return False


class AuthMiddleware:
    """Reject ``/api`` requests without the access token, when one is configured."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or scope.get("method") == "OPTIONS"  # CORS preflight carries no credentials
            or not path.startswith("/api")
            or path.startswith(PUBLIC_PATHS)
        ):
            await self.app(scope, receive, send)
            return

        token = _token(scope["app"])
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if not is_authorized(token, headers):
            response = JSONResponse(
                {"detail": "Sign in required: send the FrostWatch access token."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


# ── Routes ────────────────────────────────────────────────────────────────────

router = APIRouter()


class AuthStatus(BaseModel):
    auth_required: bool
    authenticated: bool
    # Viewer mode: the UI hides every control that would change something.
    read_only: bool = False


class LoginRequest(BaseModel):
    token: str


@router.get("/auth/status", response_model=AuthStatus)
async def auth_status(request: Request) -> AuthStatus:
    token = _token(request.app)
    headers = {k.lower(): v for k, v in request.headers.items()}
    return AuthStatus(
        auth_required=bool(token),
        authenticated=is_authorized(token, headers),
        read_only=is_read_only(request.app),
    )


@router.post("/auth/login", response_model=AuthStatus)
@limiter.limit("10/minute")
async def login(request: Request, body: LoginRequest, response: Response) -> AuthStatus:
    token = _token(request.app)
    if not token:
        return AuthStatus(
            auth_required=False, authenticated=True, read_only=is_read_only(request.app)
        )
    if not hmac.compare_digest(body.token.strip(), token):
        raise HTTPException(status_code=401, detail="That access token is not right.")
    response.set_cookie(
        COOKIE_NAME,
        session_value(token),
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path="/",
    )
    return AuthStatus(auth_required=True, authenticated=True, read_only=is_read_only(request.app))


@router.post("/auth/logout", response_model=AuthStatus)
async def logout(request: Request, response: Response) -> AuthStatus:
    response.delete_cookie(COOKIE_NAME, path="/")
    return AuthStatus(
        auth_required=bool(_token(request.app)),
        authenticated=False,
        read_only=is_read_only(request.app),
    )


@router.get("/health", include_in_schema=False)
async def health() -> dict:
    return {"status": "ok"}
