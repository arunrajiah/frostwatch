"""dbt model cost: synced totals, API output, run windows and threshold alerts."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from frostwatch.api.routes.dbt import _attribute_credits
from frostwatch.api.routes.sync import _check_dbt_thresholds, _sync_dbt_usage
from frostwatch.core.config import FrostWatchConfig
from frostwatch.core.db import (
    CachedDbtModelUsage,
    DbtModelThresholdAlert,
    get_db,
    init_account_dbs,
)
from frostwatch.snowflake.queries import DBT_USAGE_ESTIMATED_SQL, DBT_USAGE_SQL

NOW = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
TODAY = NOW.date()


def _model(node_id, day, credits, queries=1, exec_ms=1000):
    return {
        "NODE_ID": node_id,
        "USAGE_DATE": day,
        "USAGE_MINUTE": None,
        "QUERY_COUNT": queries,
        "EXECUTION_TIME_MS": exec_ms,
        "CREDITS_USED": credits,
    }


def _minute(minute, credits):
    return {"NODE_ID": None, "USAGE_DATE": None, "USAGE_MINUTE": minute, "CREDITS_USED": credits}


class FakeSnowflake:
    def __init__(self, rows, attribution_readable=True):
        self.rows = rows
        self.attribution_readable = attribution_readable
        self.ran: list[str] = []

    async def execute(self, sql, params=None):
        self.ran.append(sql)
        if "QUERY_ATTRIBUTION_HISTORY" in sql and not self.attribution_readable:
            raise RuntimeError("not authorized")
        return self.rows


@pytest.fixture
async def config(tmp_path):
    cfg = FrostWatchConfig(db_path=tmp_path / "fw.db", credits_per_dollar=3.0)
    await init_account_dbs(cfg)
    return cfg


async def test_model_costs_reach_the_api(config, monkeypatch):
    rows = [
        _model("model.shop.orders", TODAY, 2.0, queries=3, exec_ms=6000),
        _model("model.shop.orders", TODAY - timedelta(days=1), 1.0, queries=1, exec_ms=2000),
        _model("model.shop.customers", TODAY, 0.5),
    ]
    assert await _sync_dbt_usage(FakeSnowflake(rows), NOW) == 3
    monkeypatch.setattr("frostwatch.api.app.load_config", lambda: config)
    from frostwatch.api.app import create_app

    with TestClient(create_app()) as client:
        body = client.get("/api/dbt?days=30").json()
    assert [m["dbt_model"] for m in body] == ["orders", "customers"]
    assert body[0]["total_credits"] == 3.0
    assert body[0]["total_cost_usd"] == 9.0  # credits_per_dollar is USD per credit
    assert body[0]["query_count"] == 4
    assert body[0]["avg_execution_ms"] == 2000


async def test_resync_replaces_rather_than_adds(config):
    await _sync_dbt_usage(
        FakeSnowflake([_model("model.a.x", TODAY, 5.0), _model("model.a.gone", TODAY, 1.0)]), NOW
    )
    await _sync_dbt_usage(FakeSnowflake([_model("model.a.x", TODAY, 7.0)]), NOW)
    async with get_db() as session:
        rows = (await session.execute(select(CachedDbtModelUsage))).scalars().all()
    assert [(r.dbt_model, r.credits_used) for r in rows] == [("x", 7.0)]


async def test_falls_back_when_attribution_is_not_readable(config):
    client = FakeSnowflake([_model("model.a.x", TODAY, 1.0)], attribution_readable=False)
    assert await _sync_dbt_usage(client, NOW) == 1
    assert client.ran == [DBT_USAGE_SQL, DBT_USAGE_ESTIMATED_SQL]


async def test_run_credits_use_the_run_window(config):
    start = NOW.replace(second=30)
    rows = [
        _minute(NOW - timedelta(minutes=1), 100.0),
        _minute(NOW, 1.0),  # the run's first, partial minute
        _minute(NOW + timedelta(minutes=5), 2.0),
        _minute(NOW + timedelta(minutes=11), 100.0),
    ]
    await _sync_dbt_usage(FakeSnowflake(rows), NOW)
    assert await _attribute_credits(start, start + timedelta(minutes=10)) == 3.0
    assert await _attribute_credits(start + timedelta(days=2), start + timedelta(days=3)) == 0.0


async def test_threshold_alerts_cover_yesterday_once_per_day(config):
    yesterday = TODAY - timedelta(days=1)
    rows = [
        _model("model.a.big", yesterday, 2.0),
        _model("model.a.small", yesterday, 0.1),
        _model("model.a.old", TODAY - timedelta(days=3), 9.0),
    ]
    await _sync_dbt_usage(FakeSnowflake(rows), NOW)
    await _check_dbt_thresholds(1.0, NOW)
    # Snowflake catches up: same day, more credits.
    await _sync_dbt_usage(FakeSnowflake([_model("model.a.big", yesterday, 3.0)]), NOW)
    await _check_dbt_thresholds(1.0, NOW)
    async with get_db() as session:
        alerts = (await session.execute(select(DbtModelThresholdAlert))).scalars().all()
    assert [(a.dbt_model, a.credits_used) for a in alerts] == [("big", 3.0)]
