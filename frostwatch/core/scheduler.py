from __future__ import annotations

from datetime import UTC
from typing import TYPE_CHECKING, Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

if TYPE_CHECKING:
    from frostwatch.core.config import FrostWatchConfig


def _parse_cron(cron_expr: str) -> CronTrigger:
    parts = cron_expr.strip().split()
    if len(parts) != 5:
        raise ValueError(f"Invalid cron expression: {cron_expr!r}. Expected 5 fields.")
    minute, hour, day, month, day_of_week = parts
    return CronTrigger(
        minute=minute,
        hour=hour,
        day=day,
        month=month,
        day_of_week=day_of_week,
    )


def create_scheduler(config: FrostWatchConfig, app_state: Any) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()

    async def sync_job() -> None:
        from frostwatch.api.routes.sync import run_sync
        from frostwatch.core.accounts import list_accounts
        from frostwatch.snowflake.client import SnowflakeClient

        for acct in list_accounts(app_state.config):
            if not acct.snowflake_account:
                continue
            client = SnowflakeClient(acct.config)
            await run_sync(acct.config, client, app_state.llm_provider, acct.name)

    async def report_job() -> None:
        from frostwatch.core.accounts import list_accounts

        accounts = list_accounts(app_state.config)
        for acct in accounts:
            if not acct.snowflake_account:
                continue
            label = acct.label if len(accounts) > 1 else None
            await _report_for_account(acct.config, acct.name, label)

    async def _report_for_account(
        current_config: FrostWatchConfig, account: str, label: str | None
    ) -> None:
        from datetime import datetime, timedelta

        from sqlalchemy import select

        from frostwatch.alerts.email import send_email_digest
        from frostwatch.alerts.slack import send_slack_digest
        from frostwatch.analysis.anomaly import detect_anomalies
        from frostwatch.analysis.cost import compute_cost_breakdown
        from frostwatch.analysis.recommendations import generate_report
        from frostwatch.api.routes.sync import run_sync
        from frostwatch.core.accounts import use_account
        from frostwatch.core.db import CachedQuery, CachedWarehouseMetric, get_db
        from frostwatch.snowflake.client import SnowflakeClient

        client = SnowflakeClient(current_config)
        await run_sync(current_config, client, account=account)

        cutoff = datetime.now(UTC) - timedelta(days=7)
        with use_account(account):
            async with get_db() as session:
                q_result = await session.execute(
                    select(CachedQuery).where(CachedQuery.start_time >= cutoff)
                )
                queries = [
                    {c.name: getattr(row, c.name) for c in CachedQuery.__table__.columns}
                    for row in q_result.scalars().all()
                ]

                wm_result = await session.execute(select(CachedWarehouseMetric))
                warehouse_metrics = [
                    {c.name: getattr(row, c.name) for c in CachedWarehouseMetric.__table__.columns}
                    for row in wm_result.scalars().all()
                ]

        cost_breakdown = compute_cost_breakdown(
            queries, warehouse_metrics, current_config.credits_per_dollar
        )
        anomalies = detect_anomalies(warehouse_metrics, current_config)

        llm = app_state.llm_provider
        report_text = await generate_report(
            llm, queries, [a.model_dump() for a in anomalies], cost_breakdown, period_days=7
        )
        if label:
            report_text = f"Account: {label}\n\n{report_text}"

        cost_summary = {
            "total_credits_7d": cost_breakdown.total_credits,
            "total_cost_usd_7d": cost_breakdown.total_cost_usd,
        }

        if current_config.slack_webhook_url:
            await send_slack_digest(current_config.slack_webhook_url, report_text, cost_summary)

        if current_config.email_smtp_host and current_config.email_recipients:
            await send_email_digest(current_config, report_text, cost_summary)

        if any(t.slack_webhook_url for t in current_config.teams):
            from frostwatch.alerts.team_digest import (
                DIGEST_DAYS,
                plan_team_digests,
                send_team_digests,
            )
            from frostwatch.api.routes.users import _load

            with use_account(account):
                usage, metrics = await _load(DIGEST_DAYS)
            await send_team_digests(plan_team_digests(current_config, usage, metrics, label))

    try:
        cron_trigger = _parse_cron(config.schedule_cron)
    except ValueError:
        cron_trigger = CronTrigger(day_of_week="mon", hour=8, minute=0)

    try:
        sync_trigger = _parse_cron(config.sync_cron)
    except ValueError:
        sync_trigger = CronTrigger(hour="*/6")

    scheduler.add_job(
        sync_job,
        trigger=sync_trigger,
        id="sync_job",
        name="Snowflake Data Sync",
        replace_existing=True,
        misfire_grace_time=300,
    )

    scheduler.add_job(
        report_job,
        trigger=cron_trigger,
        id="report_job",
        name="Weekly Report & Alerts",
        replace_existing=True,
        misfire_grace_time=600,
    )

    return scheduler


def get_jobs_info(scheduler: AsyncIOScheduler) -> list[dict]:
    jobs = []
    for job in scheduler.get_jobs():
        next_run = job.next_run_time
        jobs.append(
            {
                "job_id": job.id,
                "name": job.name,
                "next_run_time": next_run.isoformat() if next_run else None,
                "trigger_description": str(job.trigger),
            }
        )
    return jobs
