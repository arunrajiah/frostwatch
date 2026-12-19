"""Per-user cost attribution: who is spending the credits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select

from frostwatch.analysis.user_costs import (
    UserCostSummary,
    UserDetail,
    compute_user_costs,
    compute_user_detail,
)
from frostwatch.core.accounts import request_config
from frostwatch.core.db import CachedUserUsage, CachedWarehouseMetric, get_db

router = APIRouter()


async def _load(days: int) -> tuple[list[dict], list[dict]]:
    """Usage and metering rows for the window and the one before it (for the trend)."""
    cutoff = datetime.now(UTC).date() - timedelta(days=2 * days)
    async with get_db() as session:
        usage_result = await session.execute(
            select(CachedUserUsage).where(CachedUserUsage.date >= cutoff)
        )
        usage = [
            {c.name: getattr(row, c.name) for c in CachedUserUsage.__table__.columns}
            for row in usage_result.scalars().all()
        ]
        metric_result = await session.execute(
            select(CachedWarehouseMetric).where(CachedWarehouseMetric.date >= cutoff)
        )
        metrics = [
            {"warehouse_name": m.warehouse_name, "date": m.date, "credits_used": m.credits_used}
            for m in metric_result.scalars().all()
        ]
    return usage, metrics


@router.get("/users", response_model=UserCostSummary)
async def get_user_costs(
    request: Request,
    days: int = Query(default=30, ge=1, le=90),
) -> UserCostSummary:
    """Credits and cost per Snowflake user, with idle warehouse time kept separate."""
    config = request_config(request)
    usage, metrics = await _load(days)
    return compute_user_costs(
        usage,
        metrics,
        credits_per_dollar=config.credits_per_dollar,
        days=days,
        today=datetime.now(UTC).date(),
        user_budgets=config.user_credit_budgets or {},
    )


@router.get("/users/detail", response_model=UserDetail)
async def get_user_detail(
    request: Request,
    name: str = Query(min_length=1, max_length=256),
    days: int = Query(default=30, ge=1, le=90),
) -> UserDetail:
    """Daily and per-warehouse breakdown for one user."""
    config = request_config(request)
    usage, metrics = await _load(days)
    detail = compute_user_detail(
        usage,
        metrics,
        credits_per_dollar=config.credits_per_dollar,
        days=days,
        today=datetime.now(UTC).date(),
        user_name=name,
    )
    if detail is None:
        raise HTTPException(status_code=404, detail=f"No activity for user {name!r}")
    return detail
