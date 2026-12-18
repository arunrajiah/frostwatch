"""Per-user cost attribution."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from frostwatch.analysis.user_costs import (
    OTHER_USERS,
    attribute_compute,
    compute_user_costs,
    compute_user_detail,
)
from frostwatch.core.config import FrostWatchConfig
from frostwatch.core.db import CachedUserUsage, CachedWarehouseMetric, get_db, init_account_dbs

TODAY = date(2026, 12, 18)


def _usage(user, wh, d, *, exec_ms=0.0, cloud=0.0, attributed=None, queries=1):
    return {
        "user_name": user,
        "warehouse_name": wh,
        "date": d,
        "query_count": queries,
        "execution_time_ms": exec_ms,
        "cloud_services_credits": cloud,
        "attributed_credits": attributed,
    }


def _metric(wh, d, credits):
    return {"warehouse_name": wh, "date": d, "credits_used": credits}


def _by_name(summary):
    return {u.user_name: u for u in summary.users}


# ── Attribution ───────────────────────────────────────────────────────────────


def test_snowflake_attribution_keeps_idle_time_separate():
    usage = [
        _usage("ALICE", "WH", TODAY, attributed=6.0, cloud=0.5),
        _usage("BOB", "WH", TODAY, attributed=2.0),
    ]
    summary = compute_user_costs(usage, [_metric("WH", TODAY, 10.0)], 3.0, 7, TODAY)
    users = _by_name(summary)
    assert summary.method == "attributed"
    assert users["ALICE"].compute_credits == 6.0
    assert users["ALICE"].cloud_services_credits == 0.5
    assert users["ALICE"].credits == 6.5
    assert users["ALICE"].cost_usd == 19.5  # credits_per_dollar is USD per credit
    assert users["BOB"].credits == 2.0
    assert summary.idle_credits == 2.0  # 10 metered - 8 attributed
    assert summary.total_credits == 8.5
    assert [u.user_name for u in summary.users] == ["ALICE", "BOB"]


def test_estimate_splits_metered_credits_by_execution_time():
    usage = [
        _usage("ALICE", "WH", TODAY, exec_ms=3000),
        _usage("BOB", "WH", TODAY, exec_ms=1000),
    ]
    summary = compute_user_costs(usage, [_metric("WH", TODAY, 8.0)], 1.0, 7, TODAY)
    users = _by_name(summary)
    assert summary.method == "estimated"
    assert users["ALICE"].compute_credits == 6.0
    assert users["BOB"].compute_credits == 2.0
    assert summary.idle_credits == 0.0
    assert users["ALICE"].pct_of_total == 75.0


def test_lagging_attribution_falls_back_to_estimate_per_warehouse_day():
    yesterday = TODAY - timedelta(days=1)
    usage = [
        _usage("ALICE", "WH", yesterday, exec_ms=100, attributed=4.0),
        # Today the attribution view has not caught up yet: all zeros.
        _usage("ALICE", "WH", TODAY, exec_ms=100, attributed=0.0),
    ]
    metrics = [_metric("WH", yesterday, 5.0), _metric("WH", TODAY, 3.0)]
    compute, idle, mode = attribute_compute(usage, metrics)
    assert compute == [4.0, 3.0]
    assert idle == {("WH", yesterday): 1.0, ("WH", TODAY): 0.0}
    assert mode == {("WH", yesterday): "attributed", ("WH", TODAY): "estimated"}
    assert compute_user_costs(usage, metrics, 1.0, 7, TODAY).method == "mixed"


def test_warehouse_with_no_user_queries_is_all_idle():
    usage = [_usage("ALICE", "WH", TODAY, attributed=1.0)]
    metrics = [_metric("WH", TODAY, 1.0), _metric("IDLE_WH", TODAY, 4.0)]
    summary = compute_user_costs(usage, metrics, 1.0, 7, TODAY)
    assert summary.idle_credits == 4.0
    assert summary.total_credits == 1.0


def test_queries_without_a_warehouse_only_cost_cloud_services():
    usage = [_usage("LOADER", "", TODAY, cloud=0.3, attributed=0.0, queries=200)]
    summary = compute_user_costs(usage, [], 1.0, 7, TODAY)
    loader = _by_name(summary)["LOADER"]
    assert loader.credits == 0.3
    assert loader.compute_credits == 0.0
    assert loader.query_count == 200
    assert loader.top_warehouse is None
    assert summary.method == "none"


def test_activity_outside_the_window_is_ignored():
    usage = [
        _usage("ALICE", "WH", TODAY - timedelta(days=7), attributed=5.0),
        _usage("ALICE", "WH", TODAY + timedelta(days=1), attributed=5.0),
        _usage("ALICE", "WH", TODAY - timedelta(days=6), attributed=1.0),
    ]
    summary = compute_user_costs(usage, [], 1.0, 7, TODAY)
    assert summary.start_date == (TODAY - timedelta(days=6)).isoformat()
    assert _by_name(summary)["ALICE"].credits == 1.0


# ── Budgets, trend and series ─────────────────────────────────────────────────


def test_budgets_scale_with_the_window_and_include_idle_budgeted_users():
    usage = [_usage("ALICE", "WH", TODAY, attributed=15.0)]
    summary = compute_user_costs(
        usage, [], 1.0, 7, TODAY, user_budgets={"ALICE": 2.0, "CAROL": 1.0}
    )
    users = _by_name(summary)
    assert users["ALICE"].period_budget == 14.0
    assert users["ALICE"].over_budget is True
    assert users["ALICE"].pct_of_budget == pytest.approx(107.1)
    assert users["CAROL"].credits == 0.0
    assert users["CAROL"].over_budget is False
    assert summary.user_count == 1  # CAROL is listed for her budget, but did nothing


def test_trend_against_the_previous_period():
    usage = [
        _usage("ALICE", "WH", TODAY, attributed=6.0),
        _usage("ALICE", "WH", TODAY - timedelta(days=8), attributed=4.0),
        _usage("BOB", "WH", TODAY, attributed=1.0),
        _usage("OLD", "WH", TODAY - timedelta(days=13), attributed=1.0),
    ]
    summary = compute_user_costs(usage, [], 1.0, 7, TODAY)
    users = _by_name(summary)
    assert summary.has_previous_period is True
    assert users["ALICE"].previous_credits == 4.0
    assert users["ALICE"].change_pct == 50.0
    assert users["BOB"].previous_credits == 0.0
    assert users["BOB"].change_pct is None  # new this period: no percentage
    assert "OLD" not in users  # only active in the previous period


def test_no_trend_when_history_does_not_cover_the_previous_period():
    usage = [_usage("ALICE", "WH", TODAY - timedelta(days=10), attributed=1.0)]
    summary = compute_user_costs(usage, [], 1.0, 7, TODAY)
    assert summary.has_previous_period is False
    assert summary.users == []


def test_daily_series_has_top_users_plus_other():
    usage = [
        _usage(f"U{i}", "WH", TODAY - timedelta(days=1), attributed=float(10 - i)) for i in range(4)
    ]
    summary = compute_user_costs(usage, [], 1.0, 5, TODAY, series_top_n=2)
    assert summary.series_users == ["U0", "U1", OTHER_USERS]
    assert len(summary.daily) == 5
    assert summary.daily[-1].date == TODAY.isoformat()
    point = summary.daily[-2].credits
    assert point == {"U0": 10.0, "U1": 9.0, OTHER_USERS: 15.0}
    assert summary.daily[0].credits == {"U0": 0.0, "U1": 0.0, OTHER_USERS: 0.0}


def test_user_detail_breaks_down_by_warehouse_and_day():
    usage = [
        _usage("ALICE", "WH_A", TODAY, attributed=3.0, cloud=0.2, queries=4),
        _usage("ALICE", "WH_B", TODAY, attributed=1.0, queries=2),
        _usage("BOB", "WH_A", TODAY, attributed=9.0),
    ]
    detail = compute_user_detail(usage, [], 2.0, 3, TODAY, "ALICE")
    assert detail is not None
    assert detail.credits == 4.2
    assert detail.cost_usd == 8.4
    assert detail.query_count == 6
    assert [(w.warehouse_name, w.pct_of_user) for w in detail.by_warehouse] == [
        ("WH_A", 75.0),
        ("WH_B", 25.0),
    ]
    assert [d.compute_credits for d in detail.daily] == [0.0, 0.0, 4.0]
    assert compute_user_detail(usage, [], 2.0, 3, TODAY, "NOBODY") is None


# ── Sync and API ──────────────────────────────────────────────────────────────


class _FakeSnowflake:
    def __init__(self, attribution_error: bool = False):
        self.attribution_error = attribution_error

    async def execute(self, sql, params=None):
        if "QUERY_ATTRIBUTION_HISTORY" in sql:
            if self.attribution_error:
                raise RuntimeError("Insufficient privileges")
            return [
                {
                    "USER_NAME": "ALICE",
                    "WAREHOUSE_NAME": "WH",
                    "USAGE_DATE": TODAY,
                    "ATTRIBUTED_CREDITS": 2.5,
                }
            ]
        return [
            {
                "USER_NAME": "ALICE",
                "WAREHOUSE_NAME": "WH",
                "USAGE_DATE": datetime(2026, 12, 18, tzinfo=UTC),
                "QUERY_COUNT": 12,
                "EXECUTION_TIME_MS": 60000,
                "CLOUD_SERVICES_CREDITS": 0.1,
            },
            {
                "USER_NAME": "ALICE",
                "WAREHOUSE_NAME": "",
                "USAGE_DATE": "2026-12-18",
                "QUERY_COUNT": 3,
                "EXECUTION_TIME_MS": 0,
                "CLOUD_SERVICES_CREDITS": 0.05,
            },
        ]


async def _stored_usage():
    async with get_db() as session:
        result = await session.execute(
            select(CachedUserUsage).order_by(CachedUserUsage.warehouse_name)
        )
        return [(r.warehouse_name, r.query_count, r.attributed_credits) for r in result.scalars()]


@pytest.mark.parametrize(
    ("attribution_error", "expected"),
    [
        (False, [("", 3, 0.0), ("WH", 12, 2.5)]),
        (True, [("", 3, None), ("WH", 12, None)]),
    ],
)
async def test_sync_stores_user_usage(tmp_path, attribution_error, expected):
    from frostwatch.api.routes.sync import _sync_user_usage

    await init_account_dbs(FrostWatchConfig(data_dir=tmp_path))
    stored = await _sync_user_usage(
        _FakeSnowflake(attribution_error=attribution_error), datetime.now(UTC)
    )
    assert stored == 2
    assert await _stored_usage() == expected
    # Re-syncing updates the rows in place.
    await _sync_user_usage(_FakeSnowflake(), datetime.now(UTC))
    assert await _stored_usage() == [("", 3, 0.0), ("WH", 12, 2.5)]


@pytest.fixture
def client(tmp_path, monkeypatch):
    config = FrostWatchConfig(
        data_dir=tmp_path, credits_per_dollar=2.0, user_credit_budgets={"ALICE": 1.0}
    )
    monkeypatch.setattr("frostwatch.api.app.load_config", lambda: config)
    from frostwatch.api.app import create_app

    with TestClient(create_app()) as test_client:
        test_client.portal.call(_seed_api_data)
        yield test_client


async def _seed_api_data():
    today = datetime.now(UTC).date()
    now = datetime.now(UTC)
    async with get_db() as session:
        session.add(
            CachedWarehouseMetric(
                warehouse_name="WH", date=today, credits_used=10.0, cost_usd=0.0, synced_at=now
            )
        )
        for user, credits in [("ALICE", 6.0), ("BOB", 2.0)]:
            session.add(
                CachedUserUsage(
                    user_name=user,
                    warehouse_name="WH",
                    date=today,
                    query_count=5,
                    execution_time_ms=1000.0,
                    cloud_services_credits=0.0,
                    attributed_credits=credits,
                    synced_at=now,
                )
            )


def test_users_api(client):
    response = client.get("/api/users", params={"days": 7})
    assert response.status_code == 200
    body = response.json()
    assert body["method"] == "attributed"
    assert body["idle_credits"] == 2.0
    assert body["total_cost_usd"] == 16.0
    alice = body["users"][0]
    assert alice["user_name"] == "ALICE"
    assert alice["over_budget"] is False  # 6 credits against 7 x 1.0
    assert alice["period_budget"] == 7.0

    detail = client.get("/api/users/detail", params={"name": "BOB", "days": 7})
    assert detail.status_code == 200
    assert detail.json()["by_warehouse"][0]["credits"] == 2.0

    assert client.get("/api/users/detail", params={"name": "NOBODY"}).status_code == 404
    assert client.get("/api/users", params={"days": 0}).status_code == 422
