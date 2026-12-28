from __future__ import annotations

import contextlib
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import Date, DateTime, Float, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from frostwatch.core.accounts import DEFAULT_ACCOUNT, current_account, list_accounts

if TYPE_CHECKING:
    from frostwatch.core.config import FrostWatchConfig

# One SQLite database per Snowflake account (see core.accounts).
_engines: dict[str, AsyncEngine] = {}
_session_factories: dict[str, async_sessionmaker[AsyncSession]] = {}
_default_account: str = DEFAULT_ACCOUNT


class Base(DeclarativeBase):
    pass


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    rows_synced: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class CachedQuery(Base):
    __tablename__ = "cached_queries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query_id: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    warehouse_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    user_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    role_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    database_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    schema_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    execution_time_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    bytes_scanned: Mapped[float | None] = mapped_column(Float, nullable=True)
    partitions_scanned: Mapped[float | None] = mapped_column(Float, nullable=True)
    partitions_total: Mapped[float | None] = mapped_column(Float, nullable=True)
    credits_used: Mapped[float | None] = mapped_column(Float, nullable=True)
    start_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    query_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    query_tag: Mapped[str | None] = mapped_column(String(512), nullable=True)
    dbt_model: Mapped[str | None] = mapped_column(String(256), nullable=True)
    status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class CachedWarehouseMetric(Base):
    __tablename__ = "cached_warehouse_metrics"
    __table_args__ = (UniqueConstraint("warehouse_name", "date", name="uq_wh_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    warehouse_name: Mapped[str] = mapped_column(String(256), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    credits_used: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    synced_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class CachedUsage(Base):
    """Query activity per user, role, warehouse and day (every query, not a top-N sample).

    One row per (user, role, warehouse, day), so per-user, per-role and per-team
    totals each count a query once. ``attributed_credits`` is Snowflake's own
    compute attribution from QUERY_ATTRIBUTION_HISTORY; it is NULL when that view
    is not readable, and compute is then estimated from execution time (see
    analysis.user_costs).
    """

    __tablename__ = "cached_usage"
    __table_args__ = (
        UniqueConstraint("user_name", "role_name", "warehouse_name", "date", name="uq_usage"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    # Empty string when Snowflake recorded no role.
    role_name: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    # Empty string for queries that ran without a warehouse (cloud services only).
    warehouse_name: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    query_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    execution_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cloud_services_credits: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    attributed_credits: Mapped[float | None] = mapped_column(Float, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class CachedDbtModelUsage(Base):
    """Cost of every query dbt ran for a model, per model and day."""

    __tablename__ = "cached_dbt_model_usage"
    __table_args__ = (UniqueConstraint("dbt_model", "date", name="uq_dbt_model_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dbt_model: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    query_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    execution_time_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    credits_used: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    synced_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class CachedDbtMinute(Base):
    """Credits of all dbt model queries started in a minute (UTC), to cost dbt Cloud runs."""

    __tablename__ = "cached_dbt_minutes"

    minute: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    credits_used: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class AnomalyRecord(Base):
    __tablename__ = "anomalies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    anomaly_type: Mapped[str] = mapped_column(String(128), nullable=False)
    warehouse_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="medium")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReportRecord(Base):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    period_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    summary_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class AdvisorRun(Base):
    """One Savings Advisor audit, stored as JSON (see analysis.advisor.AuditResult)."""

    __tablename__ = "advisor_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    monthly_savings_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)


class SettingsStore(Base):
    __tablename__ = "settings_store"

    key: Mapped[str] = mapped_column(String(256), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class QueryRewrite(Base):
    __tablename__ = "query_rewrites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query_id: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rewrite_suggestion: Mapped[str | None] = mapped_column(Text, nullable=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class DbtCloudRun(Base):
    """Metadata for a dbt Cloud job run, synced from the dbt Cloud API."""

    __tablename__ = "dbt_cloud_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False, index=True)
    job_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    job_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    environment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    environment_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    project_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    triggered_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    models_executed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    credits_used: Mapped[float | None] = mapped_column(Float, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class DbtModelThresholdAlert(Base):
    """Fired when a dbt model exceeds its daily credit threshold."""

    __tablename__ = "dbt_model_threshold_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    dbt_model: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    period_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    credits_used: Mapped[float] = mapped_column(Float, nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)


class DbtModelMetadata(Base):
    """Enriched model metadata parsed from a dbt manifest.json."""

    __tablename__ = "dbt_model_metadata"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_name: Mapped[str] = mapped_column(String(256), unique=True, nullable=False, index=True)
    project_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    owner: Mapped[str | None] = mapped_column(String(256), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    materialization: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list
    schema_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    database_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class ResourceMonitor(Base):
    """Snowflake resource monitor definition, synced from ACCOUNT_USAGE."""

    __tablename__ = "resource_monitors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256), unique=True, nullable=False, index=True)
    credit_quota: Mapped[float | None] = mapped_column(Float, nullable=True)
    used_credits: Mapped[float | None] = mapped_column(Float, nullable=True)
    remaining_credits: Mapped[float | None] = mapped_column(Float, nullable=True)
    level: Mapped[str | None] = mapped_column(String(32), nullable=True)  # ACCOUNT or WAREHOUSE
    frequency: Mapped[str | None] = mapped_column(String(32), nullable=True)  # MONTHLY, DAILY, …
    start_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notify_at_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    suspend_at_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    suspend_immediately_at_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    warehouses: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list
    owner: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_on: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


async def init_db(db_path: Path, account: str = DEFAULT_ACCOUNT) -> None:
    """Open (and migrate) the SQLite database for one account."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    url = f"sqlite+aiosqlite:///{db_path}"
    engine = create_async_engine(url, echo=False, future=True)

    async with engine.begin() as conn:
        await conn.execute(text("PRAGMA journal_mode=WAL"))
        await conn.run_sync(Base.metadata.create_all)
        # Inline migrations for columns added after initial release
        for migration_sql in [
            "ALTER TABLE cached_queries ADD COLUMN dbt_model VARCHAR(256)",
            "ALTER TABLE cached_queries ADD COLUMN partitions_scanned FLOAT",
            "ALTER TABLE cached_queries ADD COLUMN partitions_total FLOAT",
        ]:
            with contextlib.suppress(Exception):
                await conn.execute(text(migration_sql))

    old = _engines.get(account)
    _engines[account] = engine
    _session_factories[account] = async_sessionmaker(engine, expire_on_commit=False)
    if old is not None and old is not engine:
        await old.dispose()


async def init_account_dbs(config: FrostWatchConfig) -> None:
    """Open the database of every configured account; the first is the default."""
    global _default_account
    accounts = list_accounts(config)
    for acct in accounts:
        await init_db(acct.db_path, acct.name)
    _default_account = accounts[0].name


def active_account() -> str:
    """Name of the account get_db() would open right now."""
    return current_account() or _default_account


def initialized_accounts() -> list[str]:
    return list(_session_factories)


@asynccontextmanager
async def get_db(account: str | None = None) -> AsyncGenerator[AsyncSession, None]:
    """Session on the given account's database, else the current or default one."""
    name = account or current_account() or _default_account
    factory = _session_factories.get(name)
    if factory is None:
        if not _session_factories:
            raise RuntimeError("Database not initialized. Call init_db() first.")
        raise RuntimeError(f"No database open for account {name!r}")
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
