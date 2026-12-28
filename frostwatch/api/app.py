from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from frostwatch.api.auth import AuthMiddleware
from frostwatch.api.auth import router as auth_router
from frostwatch.api.limiter import limiter
from frostwatch.api.read_only import ReadOnlyMiddleware
from frostwatch.api.routes.accounts import router as accounts_router
from frostwatch.api.routes.advisor import router as advisor_router
from frostwatch.api.routes.anomalies import router as anomalies_router
from frostwatch.api.routes.dashboard import router as dashboard_router
from frostwatch.api.routes.dbt import router as dbt_router
from frostwatch.api.routes.insights import router as insights_router
from frostwatch.api.routes.queries import router as queries_router
from frostwatch.api.routes.reports import router as reports_router
from frostwatch.api.routes.resource_monitors import router as resource_monitors_router
from frostwatch.api.routes.scheduler_routes import router as scheduler_router
from frostwatch.api.routes.settings import router as settings_router
from frostwatch.api.routes.sync import router as sync_router
from frostwatch.api.routes.teams import router as teams_router
from frostwatch.api.routes.users import router as users_router
from frostwatch.api.routes.warehouses import router as warehouses_router
from frostwatch.core.accounts import (
    ACCOUNT_HEADER,
    list_accounts,
    reset_current_account,
    set_current_account,
)
from frostwatch.core.config import load_config
from frostwatch.core.db import init_account_dbs
from frostwatch.core.scheduler import create_scheduler
from frostwatch.llm.factory import get_llm_provider


class AppState:
    def __init__(self):
        self.config = None
        self.scheduler = None
        self.llm_provider = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    state = AppState()

    config = load_config()
    state.config = config

    await init_account_dbs(config)

    try:
        state.llm_provider = get_llm_provider(config)
    except Exception:
        state.llm_provider = None

    scheduler = create_scheduler(config, state)
    state.scheduler = scheduler
    scheduler.start()

    app.state.config = state.config
    app.state.scheduler = state.scheduler
    app.state.llm_provider = state.llm_provider

    yield

    if scheduler.running:
        scheduler.shutdown(wait=False)


class AccountMiddleware:
    """Pick the Snowflake account for an API request.

    The account comes from the ``X-FrostWatch-Account`` header, or the
    ``account`` query parameter (for links such as the shareable report).
    Without either, requests use the first configured account.
    """

    # Cross-account endpoints that must work whatever account the UI has stored.
    _EXEMPT = ("/api/accounts",)

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api") or path.startswith(self._EXEMPT):
            await self.app(scope, receive, send)
            return

        name = ""
        for key, value in scope.get("headers", []):
            if key.decode("latin-1").lower() == ACCOUNT_HEADER:
                name = value.decode("latin-1").strip().lower()
                break
        if not name and scope.get("query_string"):
            qs = parse_qs(scope["query_string"].decode("latin-1"))
            name = (qs.get("account") or [""])[0].strip().lower()

        if name:
            config = getattr(scope["app"].state, "config", None)
            known = [a.name for a in list_accounts(config)] if config is not None else []
            if name not in known:
                response = JSONResponse(
                    {"detail": f"Unknown account {name!r}. Configured: {', '.join(known)}"},
                    status_code=404,
                )
                await response(scope, receive, send)
                return

        token = set_current_account(name or None)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_current_account(token)


def create_app() -> FastAPI:
    from frostwatch import __version__

    app = FastAPI(
        title="FrostWatch",
        description="AI-powered cost and query observability for Snowflake",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]

    cors_origins = load_config().cors_origins
    # Starlette runs the last-added middleware first: CORS, then auth, then account.
    app.add_middleware(AccountMiddleware)
    # Runs after auth, so a signed-out visitor still gets 401, not 403.
    app.add_middleware(ReadOnlyMiddleware)
    app.add_middleware(AuthMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api_prefix = "/api"
    app.include_router(auth_router, prefix=api_prefix, tags=["auth"])
    app.include_router(dashboard_router, prefix=api_prefix, tags=["dashboard"])
    app.include_router(queries_router, prefix=api_prefix, tags=["queries"])
    app.include_router(warehouses_router, prefix=api_prefix, tags=["warehouses"])
    app.include_router(users_router, prefix=api_prefix, tags=["users"])
    app.include_router(teams_router, prefix=api_prefix, tags=["teams"])
    app.include_router(anomalies_router, prefix=api_prefix, tags=["anomalies"])
    app.include_router(reports_router, prefix=api_prefix, tags=["reports"])
    app.include_router(settings_router, prefix=api_prefix, tags=["settings"])
    app.include_router(sync_router, prefix=api_prefix, tags=["sync"])
    app.include_router(scheduler_router, prefix=api_prefix, tags=["scheduler"])
    app.include_router(dbt_router, prefix=api_prefix, tags=["dbt"])
    app.include_router(insights_router, prefix=api_prefix, tags=["insights"])
    app.include_router(resource_monitors_router, prefix=api_prefix, tags=["resource-monitors"])
    app.include_router(advisor_router, prefix=api_prefix, tags=["advisor"])
    app.include_router(accounts_router, prefix=api_prefix, tags=["accounts"])

    # Installed wheel bundles the built frontend at frostwatch/frontend_dist;
    # a source checkout serves frontend/dist instead.
    _pkg_dist = Path(__file__).parent.parent / "frontend_dist"
    _repo_dist = Path(__file__).parent.parent.parent / "frontend" / "dist"
    frontend_dist = _pkg_dist if _pkg_dist.exists() else _repo_dist

    # An empty dist folder (e.g. created only to satisfy the wheel build) has no
    # assets to serve, so skip the UI instead of failing at startup.
    if (frontend_dist / "assets").is_dir():
        app.mount(
            "/assets",
            StaticFiles(directory=str(frontend_dist / "assets")),
            name="assets",
        )

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str, request: Request):
            index = frontend_dist / "index.html"
            if index.exists():
                return FileResponse(str(index))
            return {"detail": "Frontend not built. Run: cd frontend && npm run build"}

    return app


app = create_app()
