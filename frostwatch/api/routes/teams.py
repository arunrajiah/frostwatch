"""Team / cost-center attribution: which team is spending the credits."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Query, Request

from frostwatch.analysis.teams import TeamCostSummary, compute_team_costs
from frostwatch.api.routes.users import _load
from frostwatch.core.accounts import request_config

router = APIRouter()


@router.get("/teams", response_model=TeamCostSummary)
async def get_team_costs(
    request: Request,
    days: int = Query(default=30, ge=1, le=90),
) -> TeamCostSummary:
    """Credits and cost per team, from the ``teams`` rules in the config."""
    config = request_config(request)
    usage, metrics = await _load(days)
    return compute_team_costs(
        usage,
        metrics,
        credits_per_dollar=config.credits_per_dollar,
        days=days,
        today=datetime.now(UTC).date(),
        teams=config.teams,
    )
