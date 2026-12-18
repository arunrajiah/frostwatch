"""Accounts overview: every configured Snowflake account side by side.

These endpoints are exempt from account selection, so they always look across
the whole install rather than at the account picked in the UI.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import desc, func, select

from frostwatch.api.limiter import limiter
from frostwatch.core.accounts import Account, list_accounts, use_account
from frostwatch.core.db import (
    AdvisorRun,
    AnomalyRecord,
    CachedWarehouseMetric,
    SyncRun,
    get_db,
    initialized_accounts,
)

router = APIRouter()


class AccountSummary(BaseModel):
    name: str
    label: str
    snowflake_account: str
    connected: bool
    last_sync_status: str | None = None
    last_synced: datetime | None = None
    total_credits_7d: float = 0.0
    total_cost_7d: float = 0.0
    total_credits_30d: float = 0.0
    total_cost_30d: float = 0.0
    open_anomalies: int = 0
    monthly_savings_usd: float | None = None
    error: str | None = None


class AccountsOverview(BaseModel):
    accounts: list[AccountSummary]
    default_account: str
    total_credits_7d: float
    total_cost_7d: float
    total_credits_30d: float
    total_cost_30d: float
    open_anomalies: int
    monthly_savings_usd: float


async def summarize_account(acct: Account) -> AccountSummary:
    """Headline numbers for one account, read from its own database."""
    config = acct.config
    summary = AccountSummary(
        name=acct.name,
        label=acct.label,
        snowflake_account=acct.snowflake_account,
        connected=bool(acct.snowflake_account),
    )
    if acct.name not in initialized_accounts():
        summary.error = "Database not initialised"
        return summary

    now = datetime.now(UTC)
    cutoff_7d = (now - timedelta(days=7)).date()
    cutoff_30d = (now - timedelta(days=30)).date()

    with use_account(acct.name):
        async with get_db() as session:
            metrics = (
                (
                    await session.execute(
                        select(CachedWarehouseMetric).where(
                            CachedWarehouseMetric.date >= cutoff_30d
                        )
                    )
                )
                .scalars()
                .all()
            )
            open_anomalies = (
                await session.execute(
                    select(func.count())
                    .select_from(AnomalyRecord)
                    .where(AnomalyRecord.resolved_at.is_(None))
                )
            ).scalar_one()
            last_sync = (
                await session.execute(select(SyncRun).order_by(desc(SyncRun.started_at)).limit(1))
            ).scalar_one_or_none()
            advisor = (
                await session.execute(
                    select(AdvisorRun).order_by(desc(AdvisorRun.generated_at)).limit(1)
                )
            ).scalar_one_or_none()

    credits_30d = sum(float(m.credits_used or 0) for m in metrics)
    credits_7d = sum(float(m.credits_used or 0) for m in metrics if m.date >= cutoff_7d)
    summary.total_credits_7d = round(credits_7d, 4)
    summary.total_cost_7d = round(credits_7d * config.credits_per_dollar, 2)
    summary.total_credits_30d = round(credits_30d, 4)
    summary.total_cost_30d = round(credits_30d * config.credits_per_dollar, 2)
    summary.open_anomalies = int(open_anomalies or 0)
    if last_sync is not None:
        summary.last_sync_status = last_sync.status
        summary.last_synced = last_sync.finished_at or last_sync.started_at
    if advisor is not None:
        summary.monthly_savings_usd = round(advisor.monthly_savings_usd, 2)
    return summary


@router.get("/accounts", response_model=AccountsOverview)
async def get_accounts(request: Request) -> AccountsOverview:
    accounts = list_accounts(request.app.state.config)
    summaries: list[AccountSummary] = []
    for acct in accounts:
        try:
            summaries.append(await summarize_account(acct))
        except Exception as exc:  # one broken account should not hide the others
            summaries.append(
                AccountSummary(
                    name=acct.name,
                    label=acct.label,
                    snowflake_account=acct.snowflake_account,
                    connected=bool(acct.snowflake_account),
                    error=str(exc),
                )
            )

    return AccountsOverview(
        accounts=summaries,
        default_account=accounts[0].name,
        total_credits_7d=round(sum(s.total_credits_7d for s in summaries), 4),
        total_cost_7d=round(sum(s.total_cost_7d for s in summaries), 2),
        total_credits_30d=round(sum(s.total_credits_30d for s in summaries), 4),
        total_cost_30d=round(sum(s.total_cost_30d for s in summaries), 2),
        open_anomalies=sum(s.open_anomalies for s in summaries),
        monthly_savings_usd=round(sum(s.monthly_savings_usd or 0 for s in summaries), 2),
    )


@router.post("/accounts/sync")
@limiter.limit("2/minute")
async def sync_all_accounts(request: Request) -> dict:
    """Start a sync for every account that has a Snowflake connection, one after another."""
    from frostwatch.api.routes.sync import run_sync, sync_running
    from frostwatch.snowflake.client import SnowflakeClient

    accounts = [a for a in list_accounts(request.app.state.config) if a.snowflake_account]
    if not accounts:
        raise HTTPException(status_code=400, detail="No account has a Snowflake connection")
    busy = [a.name for a in accounts if sync_running(a.name)]
    if busy:
        raise HTTPException(
            status_code=409, detail=f"Sync already in progress for: {', '.join(busy)}"
        )

    llm = request.app.state.llm_provider

    async def _sync_each() -> None:
        for acct in accounts:
            await run_sync(acct.config, SnowflakeClient(acct.config), llm, acct.name)

    asyncio.create_task(_sync_each())
    return {"status": "started", "accounts": [a.name for a in accounts]}
