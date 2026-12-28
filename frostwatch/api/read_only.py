"""Read-only viewer mode: the API refuses anything that changes state or spends money.

With ``read_only: true`` every POST, PUT, PATCH and DELETE under ``/api`` gets a
403, except signing in and out. That covers saving settings, syncs (which run
queries on Snowflake), generating reports and running the savings advisor or
LLM explanations (which can cost credits or API fees). The scheduler keeps
syncing and sending digests on its own schedule; only the UI and API are locked.
"""

from __future__ import annotations

from typing import Any

from starlette.responses import JSONResponse

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
ALLOWED_PATHS = ("/api/auth/",)
READ_ONLY_DETAIL = (
    "FrostWatch is in read-only mode: changes are turned off. "
    "Ask whoever runs it to change config.yaml instead."
)


def is_read_only(app: Any) -> bool:
    config = getattr(app.state, "config", None)
    return bool(getattr(config, "read_only", False))


class ReadOnlyMiddleware:
    """Refuse ``/api`` writes with 403 when ``read_only`` is on."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        path = scope.get("path", "")
        if (
            scope["type"] == "http"
            and scope.get("method", "").upper() in WRITE_METHODS
            and path.startswith("/api")
            and not path.startswith(ALLOWED_PATHS)
            and is_read_only(scope["app"])
        ):
            response = JSONResponse({"detail": READ_ONLY_DETAIL}, status_code=403)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
