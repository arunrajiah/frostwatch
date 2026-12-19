"""Dashboard top users and user/role budgets use the same attribution as the Users page."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from frostwatch.analysis.resource_monitors import compute_budget_usage
from frostwatch.analysis.user_costs import credits_by_name
from frostwatch.core.config import FrostWatchConfig
from frostwatch.core.db import (
    CachedQuery,
    CachedUsage,
    CachedWarehouseMetric,
    get_db,
    init_account_dbs,
)

TODAY = date(2026, 12, 19)


def _row(name_col, name, wh, d, *, exec_ms=0.0, cloud=0.0, attributed=None):
    return {
        name_col: name,
        "warehouse_name": wh,
        "date": d,
        "query_count": 1,
        "execution_time_ms": exec_ms,
        "cloud_services_credits": cloud,
        "attributed_credits": attributed,
    }


def test_credits_by_name_counts_compute_and_cloud_services_in_the_window():
    usage = [
        _row("role_name", "ANALYST", "WH", TODAY, attributed=3.0, cloud=0.5),
        _row("role_name", "ANALYST", "WH", TODAY - timedelta(days=1), attributed=2.0),
        _row("role_name", "LOADER", "", TODAY, cloud=0.25, attributed=0.0),
        _row("role_name", "ANALYST", "WH", TODAY - timedelta(days=5), attributed=99.0),
    ]
    metrics = [{"warehouse_name": "WH", "date": TODAY, "credits_used": 10.0}]
    totals = credits_by_name(usage, metrics, "role_name", TODAY - timedelta(days=1), TODAY)
    # Idle time (10 - 3 metered today) is nobody's spend.
    assert totals == {"ANALYST": 5.5, "LOADER": 0.25}


def test_credits_by_name_estimates_from_execution_time_without_attribution():
    usage = [
        _row("user_name", "ALICE", "WH", TODAY, exec_ms=900),
        _row("user_name", "BOB", "WH", TODAY, exec_ms=100),
    ]
    metrics = [{"warehouse_name": "WH", "date": TODAY, "credits_used": 20.0}]
    assert credits_by_name(usage, metrics, "user_name", TODAY, TODAY) == {
        "ALICE": 18.0,
        "BOB": 2.0,
    }


def test_budget_usage_from_credit_maps():
    usage = compute_budget_usage(
        {"ALICE": 15.0, "BOB": 1.0},
        {"ANALYST": 16.0},
        {"ALICE": 2.0, "CAROL": 1.0},
        {"ANALYST": 10.0},
        days=7,
    )
    users = {u["name"]: u for u in usage["users"]}
    assert users["ALICE"]["period_budget"] == 14.0
    assert users["ALICE"]["over_budget"] is True
    assert users["BOB"]["daily_budget"] is None
    assert users["CAROL"]["credits_used"] == 0.0  # budgeted users always listed
    assert [u["name"] for u in usage["users"]] == ["ALICE", "BOB", "CAROL"]
    assert usage["roles"][0]["pct_of_budget"] == pytest.approx(22.9)
    assert usage["roles"][0]["over_budget"] is False


class _FakeSnowflake:
    def __init__(self, attribution_error: bool = False):
        self.attribution_error = attribution_error
        self.sql: list[str] = []

    async def execute(self, sql, params=None):
        self.sql.append(sql)
        if "QUERY_ATTRIBUTION_HISTORY" in sql:
            if self.attribution_error:
                raise RuntimeError("Insufficient privileges")
            return [
                {
                    "USER_NAME": "ALICE",
                    "ROLE_NAME": role,
                    "WAREHOUSE_NAME": "WH",
                    "USAGE_DATE": TODAY,
                    "ATTRIBUTED_CREDITS": credits,
                }
                for role, credits in [("ANALYST", 4.0), ("SYSADMIN", 1.0)]
            ]
        return [
            {
                "USER_NAME": "ALICE",
                "ROLE_NAME": role,
                "WAREHOUSE_NAME": "WH",
                "USAGE_DATE": TODAY,
                "QUERY_COUNT": count,
                "EXECUTION_TIME_MS": 1000,
                "CLOUD_SERVICES_CREDITS": 0.2,
            }
            for role, count in [("ANALYST", 7), ("SYSADMIN", 2)]
        ]


@pytest.mark.parametrize(
    ("attribution_error", "expected"),
    [
        (False, [("ANALYST", 7, 4.0), ("SYSADMIN", 2, 1.0)]),
        (True, [("ANALYST", 7, None), ("SYSADMIN", 2, None)]),
    ],
)
async def test_sync_keeps_each_users_roles_apart(tmp_path, attribution_error, expected):
    from frostwatch.api.routes.sync import _sync_usage

    await init_account_dbs(FrostWatchConfig(data_dir=tmp_path))
    client = _FakeSnowflake(attribution_error=attribution_error)
    assert await _sync_usage(client, datetime.now(UTC)) == 2
    # Attribution has no role column: it is joined to QUERY_HISTORY for it.
    assert "JOIN SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY" in client.sql[1]
    async with get_db() as session:
        rows = (
            (await session.execute(select(CachedUsage).order_by(CachedUsage.role_name)))
            .scalars()
            .all()
        )
    assert [(r.role_name, r.query_count, r.attributed_credits) for r in rows] == expected


# ── API ───────────────────────────────────────────────────────────────────────


@pytest.fixture
def client(tmp_path, monkeypatch):
    config = FrostWatchConfig(
        data_dir=tmp_path,
        credits_per_dollar=2.0,
        user_credit_budgets={"ALICE": 1.0},
        role_credit_budgets={"ANALYST": 10.0},
    )
    monkeypatch.setattr("frostwatch.api.app.load_config", lambda: config)
    from frostwatch.api.app import create_app

    with TestClient(create_app()) as test_client:
        test_client.portal.call(_seed)
        yield test_client


async def _seed():
    now = datetime.now(UTC)
    today = now.date()
    async with get_db() as session:
        session.add(
            CachedWarehouseMetric(
                warehouse_name="WH", date=today, credits_used=10.0, cost_usd=0.0, synced_at=now
            )
        )
        # The old per-query cache: cloud services credits only, a tiny figure.
        session.add(
            CachedQuery(
                query_id="q1",
                warehouse_name="WH",
                user_name="ALICE",
                role_name="ANALYST",
                credits_used=0.01,
                start_time=now - timedelta(hours=1),
                synced_at=now,
            )
        )
        for user, credits in [("ALICE", 6.0), ("BOB", 2.0)]:
            session.add(
                CachedUsage(
                    user_name=user,
                    role_name="ANALYST",
                    warehouse_name="WH",
                    date=today,
                    query_count=5,
                    execution_time_ms=1000.0,
                    cloud_services_credits=0.5,
                    attributed_credits=credits,
                    synced_at=now,
                )
            )


def test_dashboard_top_users_include_warehouse_compute(client):
    body = client.get("/api/dashboard").json()
    top = {u["name"]: u for u in body["top_users"]}
    assert top["ALICE"]["credits"] == 6.5  # not the 0.01 cloud services in the query cache
    assert top["ALICE"]["cost_usd"] == 13.0
    assert top["BOB"]["credits"] == 2.5
    assert top["ALICE"]["pct_of_total"] == pytest.approx(72.22)
    assert list(top) == ["ALICE", "BOB"]


def test_budgets_use_attributed_user_and_role_spend(client):
    body = client.get("/api/resource-monitors/budgets", params={"days": 1}).json()
    users = {u["name"]: u for u in body["users"]}
    roles = {r["name"]: r for r in body["roles"]}
    assert users["ALICE"]["credits_used"] == 6.5
    assert users["ALICE"]["over_budget"] is True  # 6.5 against a 1 credit daily budget
    assert users["BOB"]["daily_budget"] is None
    assert roles["ANALYST"]["credits_used"] == 9.0
    assert roles["ANALYST"]["pct_of_budget"] == 90.0
    assert roles["ANALYST"]["over_budget"] is False
