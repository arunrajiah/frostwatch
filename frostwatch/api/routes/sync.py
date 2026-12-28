from __future__ import annotations

import contextlib
import json
import logging
import re
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from sqlalchemy import delete, desc, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from frostwatch.analysis.anomaly import detect_anomalies
from frostwatch.api.limiter import limiter
from frostwatch.api.models import SyncStatus
from frostwatch.core.accounts import request_config, use_account
from frostwatch.core.db import (
    AnomalyRecord,
    CachedDbtMinute,
    CachedDbtModelUsage,
    CachedQuery,
    CachedUsage,
    CachedWarehouseMetric,
    DbtModelThresholdAlert,
    ResourceMonitor,
    SyncRun,
    active_account,
    get_db,
)
from frostwatch.snowflake.queries import (
    ATTRIBUTION_SQL,
    DBT_USAGE_ESTIMATED_SQL,
    DBT_USAGE_SQL,
    QUERY_HISTORY_ESTIMATED_SQL,
    QUERY_HISTORY_SQL,
    RESOURCE_MONITORS_SQL,
    USAGE_SQL,
    WAREHOUSE_METERING_SQL,
)

router = APIRouter()
logger = logging.getLogger(__name__)

# Accounts with a sync in progress (one sync per account at a time).
_running_accounts: set[str] = set()


def sync_running(account: str | None = None) -> bool:
    return (account or active_account()) in _running_accounts


async def run_sync(config, snowflake_client, llm_provider=None, account: str | None = None) -> None:
    """Sync one account. ``config`` must be that account's effective config."""
    with use_account(account) if account else contextlib.nullcontext():
        name = active_account()
        _running_accounts.add(name)
        try:
            await _run_sync(config, snowflake_client, llm_provider)
        finally:
            _running_accounts.discard(name)


async def _run_sync(config, snowflake_client, llm_provider=None) -> None:
    now = datetime.now(UTC)
    sync_run_id: int | None = None

    async with get_db() as session:
        run = SyncRun(started_at=now, status="running")
        session.add(run)
        await session.flush()
        sync_run_id = run.id

    try:
        query_limit = getattr(config, "snowflake_query_limit", 500)
        query_rows = await _execute_costed(
            snowflake_client,
            QUERY_HISTORY_SQL,
            QUERY_HISTORY_ESTIMATED_SQL,
            {"days": 30, "limit": query_limit},
        )
        metric_rows = await snowflake_client.execute(WAREHOUSE_METERING_SQL, {"days": 30})
        try:
            monitor_rows = await snowflake_client.execute(RESOURCE_MONITORS_SQL, {})
        except Exception:
            monitor_rows = []  # not all accounts have resource monitors; skip gracefully

        synced_at = datetime.now(UTC)
        rows_synced = 0

        async with get_db() as session:
            for row in query_rows:
                raw_tag = str(row.get("QUERY_TAG") or row.get("query_tag") or "")
                query_text = str(row.get("QUERY_TEXT") or row.get("query_text") or "")
                stmt = sqlite_insert(CachedQuery).values(
                    query_id=str(row.get("QUERY_ID") or row.get("query_id", "")),
                    warehouse_name=row.get("WAREHOUSE_NAME") or row.get("warehouse_name"),
                    user_name=row.get("USER_NAME") or row.get("user_name"),
                    role_name=row.get("ROLE_NAME") or row.get("role_name"),
                    database_name=row.get("DATABASE_NAME") or row.get("database_name"),
                    schema_name=row.get("SCHEMA_NAME") or row.get("schema_name"),
                    execution_time_ms=_to_float(
                        row.get("EXECUTION_TIME_MS") or row.get("execution_time_ms")
                    ),
                    bytes_scanned=_to_float(row.get("BYTES_SCANNED") or row.get("bytes_scanned")),
                    partitions_scanned=_to_float(
                        row.get("PARTITIONS_SCANNED") or row.get("partitions_scanned")
                    ),
                    partitions_total=_to_float(
                        row.get("PARTITIONS_TOTAL") or row.get("partitions_total")
                    ),
                    credits_used=_to_float(row.get("CREDITS_USED") or row.get("credits_used")),
                    start_time=row.get("START_TIME") or row.get("start_time"),
                    end_time=row.get("END_TIME") or row.get("end_time"),
                    query_text=query_text,
                    query_tag=raw_tag,
                    dbt_model=_extract_dbt_model(raw_tag, query_text),
                    status=str(row.get("STATUS") or row.get("status") or ""),
                    synced_at=synced_at,
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=["query_id"],
                    set_={
                        "credits_used": stmt.excluded.credits_used,
                        "execution_time_ms": stmt.excluded.execution_time_ms,
                        "bytes_scanned": stmt.excluded.bytes_scanned,
                        "partitions_scanned": stmt.excluded.partitions_scanned,
                        "partitions_total": stmt.excluded.partitions_total,
                        "dbt_model": stmt.excluded.dbt_model,
                        "synced_at": stmt.excluded.synced_at,
                    },
                )
                await session.execute(stmt)
                rows_synced += 1

        async with get_db() as session:
            for row in metric_rows:
                wh_name = str(row.get("WAREHOUSE_NAME") or row.get("warehouse_name") or "")
                usage_date = row.get("USAGE_DATE") or row.get("usage_date")
                credits = _to_float(row.get("CREDITS_USED") or row.get("credits_used")) or 0.0
                cost_usd = credits * config.credits_per_dollar

                if not wh_name or usage_date is None:
                    continue

                if hasattr(usage_date, "date"):
                    usage_date = usage_date.date()

                stmt = sqlite_insert(CachedWarehouseMetric).values(
                    warehouse_name=wh_name,
                    date=usage_date,
                    credits_used=credits,
                    cost_usd=cost_usd,
                    synced_at=synced_at,
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=["warehouse_name", "date"],
                    set_={
                        "credits_used": stmt.excluded.credits_used,
                        "cost_usd": stmt.excluded.cost_usd,
                        "synced_at": stmt.excluded.synced_at,
                    },
                )
                await session.execute(stmt)
                rows_synced += 1

        # ── Per-user/role usage (best effort: never fails the sync) ────────
        with contextlib.suppress(Exception):
            rows_synced += await _sync_usage(snowflake_client, synced_at)

        # ── dbt model usage (best effort: never fails the sync) ────────────
        try:
            rows_synced += await _sync_dbt_usage(snowflake_client, synced_at)
        except Exception:
            logger.warning("Could not sync dbt model usage", exc_info=True)

        # ── Resource monitors ──────────────────────────────────────────────
        if monitor_rows:
            async with get_db() as session:
                for row in monitor_rows:
                    name = str(row.get("NAME") or row.get("name") or "")
                    if not name:
                        continue
                    wh_raw = row.get("WAREHOUSES") or row.get("warehouses") or ""
                    wh_list = [w.strip() for w in str(wh_raw).split(",") if w.strip()]
                    stmt = sqlite_insert(ResourceMonitor).values(
                        name=name,
                        credit_quota=_to_float(row.get("CREDIT_QUOTA") or row.get("credit_quota")),
                        used_credits=_to_float(row.get("USED_CREDITS") or row.get("used_credits")),
                        remaining_credits=_to_float(
                            row.get("REMAINING_CREDITS") or row.get("remaining_credits")
                        ),
                        level=str(row.get("LEVEL") or row.get("level") or ""),
                        frequency=str(row.get("FREQUENCY") or row.get("frequency") or ""),
                        start_time=row.get("START_TIME") or row.get("start_time"),
                        end_time=row.get("END_TIME") or row.get("end_time"),
                        notify_at_percentage=_to_float(
                            row.get("NOTIFY_AT_PERCENTAGE") or row.get("notify_at_percentage")
                        ),
                        suspend_at_percentage=_to_float(
                            row.get("SUSPEND_AT_PERCENTAGE") or row.get("suspend_at_percentage")
                        ),
                        suspend_immediately_at_percentage=_to_float(
                            row.get("SUSPEND_IMMEDIATELY_AT_PERCENTAGE")
                            or row.get("suspend_immediately_at_percentage")
                        ),
                        warehouses=json.dumps(wh_list),
                        owner=str(row.get("OWNER") or row.get("owner") or ""),
                        created_on=row.get("CREATED_ON") or row.get("created_on"),
                        synced_at=synced_at,
                    )
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["name"],
                        set_={
                            "credit_quota": stmt.excluded.credit_quota,
                            "used_credits": stmt.excluded.used_credits,
                            "remaining_credits": stmt.excluded.remaining_credits,
                            "synced_at": stmt.excluded.synced_at,
                        },
                    )
                    await session.execute(stmt)
                    rows_synced += 1

        async with get_db() as session:
            wm_result = await session.execute(select(CachedWarehouseMetric))
            all_metrics = [
                {c.name: getattr(row, c.name) for c in CachedWarehouseMetric.__table__.columns}
                for row in wm_result.scalars().all()
            ]

        anomalies = detect_anomalies(all_metrics, config)
        detection_time = datetime.now(UTC)

        if anomalies:
            async with get_db() as session:
                for a in anomalies:
                    llm_explanation: str | None = None
                    if llm_provider is not None:
                        try:
                            prompt = (
                                f"Anomaly detected: {a.anomaly_type}\n"
                                f"Warehouse: {a.warehouse_name}\n"
                                f"Severity: {a.severity}\n"
                                f"Details: {a.description}\n\n"
                                "In 2-3 sentences, explain what this anomaly means and suggest a remedy."
                            )
                            llm_explanation = await llm_provider.complete(
                                prompt, system="You are a Snowflake cost optimization expert."
                            )
                        except Exception:
                            pass
                    record = AnomalyRecord(
                        detected_at=detection_time,
                        anomaly_type=a.anomaly_type,
                        warehouse_name=a.warehouse_name,
                        severity=a.severity,
                        description=a.description,
                        llm_explanation=llm_explanation,
                    )
                    session.add(record)

        # ── dbt model threshold alerts ─────────────────────────────────────
        threshold = getattr(config, "dbt_model_credit_threshold", 0.0)
        if threshold and threshold > 0:
            await _check_dbt_thresholds(threshold, detection_time)

        # ── Savings Advisor (best effort: never fails the sync) ────────────
        try:
            from frostwatch.analysis.advisor import run_audit
            from frostwatch.api.routes.advisor import save_audit

            audit_result = await run_audit(snowflake_client, config, days=30)
            if llm_provider is not None and getattr(config, "advisor_llm_summary", False):
                from frostwatch.analysis.audit_summary import summarize_findings

                with contextlib.suppress(Exception):
                    audit_result.executive_summary = await summarize_findings(
                        llm_provider, audit_result
                    )
            await save_audit(audit_result)
        except Exception:
            pass

        async with get_db() as session:
            result = await session.execute(select(SyncRun).where(SyncRun.id == sync_run_id))
            run = result.scalar_one()
            run.status = "success"
            run.finished_at = datetime.now(UTC)
            run.rows_synced = rows_synced

    except Exception as exc:
        if sync_run_id:
            async with get_db() as session:
                result = await session.execute(select(SyncRun).where(SyncRun.id == sync_run_id))
                run = result.scalar_one_or_none()
                if run:
                    run.status = "error"
                    run.finished_at = datetime.now(UTC)
                    run.error_message = str(exc)
        raise


def _usage_key(row: dict) -> tuple[str, str, str, date] | None:
    user = str(row.get("USER_NAME") or row.get("user_name") or "")
    role = str(row.get("ROLE_NAME") or row.get("role_name") or "")
    warehouse = str(row.get("WAREHOUSE_NAME") or row.get("warehouse_name") or "")
    usage_date = row.get("USAGE_DATE") or row.get("usage_date")
    if not user or usage_date is None:
        return None
    if isinstance(usage_date, datetime):
        usage_date = usage_date.date()
    elif isinstance(usage_date, str):
        usage_date = date.fromisoformat(usage_date[:10])
    return user, role, warehouse, usage_date


async def _sync_usage(snowflake_client, synced_at: datetime, days: int = 30) -> int:
    """Store daily activity per user and role, with Snowflake's compute attribution when readable.

    QUERY_ATTRIBUTION_HISTORY needs extra privileges on some accounts; without it
    ``attributed_credits`` stays NULL and compute is estimated from execution time.
    """
    usage_rows = await snowflake_client.execute(USAGE_SQL, {"days": days})
    attributed: dict[tuple[str, str, str, date], float] | None = None
    try:
        attribution_rows = await snowflake_client.execute(ATTRIBUTION_SQL, {"days": days})
        attributed = {}
        for row in attribution_rows:
            key = _usage_key(row)
            if key is not None:
                attributed[key] = attributed.get(key, 0.0) + (
                    _to_float(row.get("ATTRIBUTED_CREDITS") or row.get("attributed_credits")) or 0.0
                )
    except Exception:
        attributed = None

    count = 0
    async with get_db() as session:
        for row in usage_rows:
            key = _usage_key(row)
            if key is None:
                continue
            user, role, warehouse, usage_date = key
            attributed_credits = None
            if attributed is not None:
                # A warehouse-less query uses no warehouse compute.
                attributed_credits = attributed.get(key, 0.0) if warehouse else 0.0
            stmt = sqlite_insert(CachedUsage).values(
                user_name=user,
                role_name=role,
                warehouse_name=warehouse,
                date=usage_date,
                query_count=int(_to_float(row.get("QUERY_COUNT") or row.get("query_count")) or 0),
                execution_time_ms=_to_float(
                    row.get("EXECUTION_TIME_MS") or row.get("execution_time_ms")
                )
                or 0.0,
                cloud_services_credits=_to_float(
                    row.get("CLOUD_SERVICES_CREDITS") or row.get("cloud_services_credits")
                )
                or 0.0,
                attributed_credits=attributed_credits,
                synced_at=synced_at,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["user_name", "role_name", "warehouse_name", "date"],
                set_={
                    "query_count": stmt.excluded.query_count,
                    "execution_time_ms": stmt.excluded.execution_time_ms,
                    "cloud_services_credits": stmt.excluded.cloud_services_credits,
                    "attributed_credits": stmt.excluded.attributed_credits,
                    "synced_at": stmt.excluded.synced_at,
                },
            )
            await session.execute(stmt)
            count += 1
    return count


async def _execute_costed(snowflake_client, sql: str, estimated_sql: str, params: dict) -> list:
    """Run *sql*, or *estimated_sql* when QUERY_ATTRIBUTION_HISTORY is not readable."""
    try:
        return await snowflake_client.execute(sql, params)
    except Exception:
        return await snowflake_client.execute(estimated_sql, params)


async def _sync_dbt_usage(snowflake_client, synced_at: datetime, days: int = 30) -> int:
    """Replace the last *days* days of dbt cost, per model and day and per minute."""
    rows = await _execute_costed(
        snowflake_client, DBT_USAGE_SQL, DBT_USAGE_ESTIMATED_SQL, {"days": days}
    )
    models: dict[tuple[str, date], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    minutes: dict[datetime, float] = defaultdict(float)
    for raw in rows:
        row = {str(k).lower(): v for k, v in raw.items()}
        credits = _to_float(row.get("credits_used")) or 0.0
        node_id, usage_date, minute = (
            row.get("node_id"),
            row.get("usage_date"),
            row.get("usage_minute"),
        )
        if node_id is None:
            if minute is not None:
                if isinstance(minute, str):
                    minute = datetime.fromisoformat(minute)
                minutes[minute.replace(tzinfo=None)] += credits
            continue
        model = _model_name(str(node_id))
        if model is None or usage_date is None:
            continue
        if isinstance(usage_date, datetime):
            usage_date = usage_date.date()
        elif isinstance(usage_date, str):
            usage_date = date.fromisoformat(usage_date[:10])
        totals = models[(model, usage_date)]
        totals[0] += _to_float(row.get("query_count")) or 0.0
        totals[1] += _to_float(row.get("execution_time_ms")) or 0.0
        totals[2] += credits

    async with get_db() as session:
        if models:
            first_day = min(d for _, d in models)
            await session.execute(
                delete(CachedDbtModelUsage).where(CachedDbtModelUsage.date >= first_day)
            )
            session.add_all(
                CachedDbtModelUsage(
                    dbt_model=model,
                    date=day,
                    query_count=int(count),
                    execution_time_ms=exec_ms,
                    credits_used=credits,
                    synced_at=synced_at,
                )
                for (model, day), (count, exec_ms, credits) in models.items()
            )
        if minutes:
            await session.execute(
                delete(CachedDbtMinute).where(CachedDbtMinute.minute >= min(minutes))
            )
            session.add_all(
                CachedDbtMinute(minute=minute, credits_used=credits)
                for minute, credits in minutes.items()
            )
    return len(models)


async def _check_dbt_thresholds(threshold: float, now: datetime) -> None:
    """Record each dbt model that used more than *threshold* credits in a day.

    Snowflake's usage views lag by hours, so yesterday is checked again as well as
    today. A model has one alert per day; later syncs update its credits.
    """
    today = now.date()
    async with get_db() as session:
        result = await session.execute(
            select(CachedDbtModelUsage).where(
                CachedDbtModelUsage.date >= today - timedelta(days=1),
                CachedDbtModelUsage.credits_used > threshold,
            )
        )
        for usage in result.scalars().all():
            period_start = datetime.combine(usage.date, time.min)
            existing = (
                (
                    await session.execute(
                        select(DbtModelThresholdAlert).where(
                            DbtModelThresholdAlert.dbt_model == usage.dbt_model,
                            DbtModelThresholdAlert.period_start == period_start,
                        )
                    )
                )
                .scalars()
                .first()
            )
            period_end = min(now.replace(tzinfo=None), period_start + timedelta(days=1))
            credits = round(usage.credits_used, 6)
            if existing is not None:
                existing.credits_used = credits
                existing.period_end = period_end
                continue
            session.add(
                DbtModelThresholdAlert(
                    detected_at=now,
                    dbt_model=usage.dbt_model,
                    period_start=period_start,
                    period_end=period_end,
                    credits_used=credits,
                    threshold=threshold,
                )
            )


_DBT_APP = re.compile(r'"app": *"dbt')
_DBT_NODE_ID = re.compile(r'"node_id": *"([^"]+)"')


def _model_name(node_id: str) -> str | None:
    """``model.project.orders`` -> ``orders``; versioned models keep it: ``orders.v2``."""
    parts = node_id.split(".", 2)
    if len(parts) < 3 or parts[0] != "model":
        return None
    return parts[2] or None


def _extract_dbt_model(query_tag: str | None, query_text: str | None = None) -> str | None:
    """dbt model a query belongs to, or None.

    Looks for dbt's JSON metadata in two places:

    * ``query_tag``, for projects that set one:
      ``{"app": "dbt", "node_id": "model.project.orders"}``, optionally wrapped in
      ``dbt_snowflake_query_tags``.
    * The comment dbt appends to every Snowflake query by default, with the same
      ``app`` and ``node_id`` keys.

    DBT_USAGE_SQL applies the same rules inside Snowflake.
    """
    node_id = _node_id_from_tag(query_tag)
    if node_id is None and query_text:
        tail = query_text[-8000:]
        match = _DBT_NODE_ID.search(tail) if _DBT_APP.search(tail) else None
        node_id = match.group(1) if match else None
    return _model_name(node_id) if node_id else None


def _node_id_from_tag(query_tag: str | None) -> str | None:
    try:
        tag = json.loads(query_tag or "")
    except (json.JSONDecodeError, TypeError):
        return None
    if isinstance(tag, dict) and "dbt_snowflake_query_tags" in tag:
        tag = tag["dbt_snowflake_query_tags"]
    if not isinstance(tag, dict) or not str(tag.get("app", "")).lower().startswith("dbt"):
        return None
    node_id = tag.get("node_id")
    return node_id if isinstance(node_id, str) else None


def _to_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@router.post("/sync")
@limiter.limit("10/minute")
async def start_sync(request: Request, background_tasks: BackgroundTasks) -> dict:
    account = active_account()
    if sync_running(account):
        raise HTTPException(status_code=409, detail="Sync already in progress")

    from frostwatch.snowflake.client import SnowflakeClient

    config = request_config(request)
    client = SnowflakeClient(config)
    llm = request.app.state.llm_provider
    background_tasks.add_task(run_sync, config, client, llm, account)
    return {"status": "started", "account": account}


@router.get("/sync/status", response_model=SyncStatus)
async def get_sync_status() -> SyncStatus:
    try:
        async with get_db() as session:
            result = await session.execute(
                select(SyncRun).order_by(desc(SyncRun.started_at)).limit(1)
            )
            last_run = result.scalar_one_or_none()

        if last_run is None:
            return SyncStatus(
                status="idle",
                last_run_at=None,
                last_error=None,
                rows_synced=None,
            )

        if sync_running():
            status = "running"
        elif last_run.status == "error":
            status = "error"
        else:
            status = "idle"

        return SyncStatus(
            status=status,
            last_run_at=last_run.finished_at or last_run.started_at,
            last_error=last_run.error_message if last_run.status == "error" else None,
            rows_synced=last_run.rows_synced,
        )

    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
