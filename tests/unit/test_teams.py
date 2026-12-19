"""Team / cost-center attribution."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from frostwatch.analysis.teams import assign_team, compute_team_costs
from frostwatch.core.accounts import list_accounts
from frostwatch.core.config import UNASSIGNED_TEAM, FrostWatchConfig, TeamConfig
from frostwatch.core.db import CachedUsage, CachedWarehouseMetric, get_db

TODAY = date(2026, 12, 19)

TEAMS = [
    TeamConfig(name="Data Platform", users=["DBT_SVC", "loader_*"], daily_budget=10.0),
    TeamConfig(name="Analytics", roles=["ANALYST", "REPORTER"]),
    TeamConfig(name="Finance", users=["CFO"], roles=["ANALYST"]),
]


def _row(user, role, wh, d=TODAY, *, exec_ms=0.0, cloud=0.0, attributed=None, queries=1):
    return {
        "user_name": user,
        "role_name": role,
        "warehouse_name": wh,
        "date": d,
        "query_count": queries,
        "execution_time_ms": exec_ms,
        "cloud_services_credits": cloud,
        "attributed_credits": attributed,
    }


# ── Rules ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("user", "role", "team"),
    [
        ("DBT_SVC", "TRANSFORMER", "Data Platform"),  # named user
        ("LOADER_EU", "SYSADMIN", "Data Platform"),  # glob, case-insensitive
        ("ALICE", "ANALYST", "Analytics"),  # role
        ("ALICE", "reporter", "Analytics"),
        ("DBT_SVC", "ANALYST", "Data Platform"),  # a user match beats a role match
        ("CFO", "ANALYST", "Finance"),  # ... even from a later team
        ("BOB", "ANALYST", "Analytics"),  # same role in two teams: the first wins
        ("BOB", "SYSADMIN", UNASSIGNED_TEAM),
        ("BOB", "", UNASSIGNED_TEAM),
    ],
)
def test_assign_team(user, role, team):
    assert assign_team(user, role, TEAMS) == team


def test_no_teams_means_everything_is_unassigned():
    assert assign_team("ALICE", "ANALYST", []) == UNASSIGNED_TEAM


# ── Costs ─────────────────────────────────────────────────────────────────────


def test_team_costs_group_users_and_roles():
    usage = [
        _row("DBT_SVC", "TRANSFORMER", "WH", attributed=6.0, cloud=0.5, queries=10),
        _row("LOADER_EU", "SYSADMIN", "WH", attributed=2.0, queries=3),
        _row("ALICE", "ANALYST", "WH", attributed=3.0, queries=4),
        _row("CARLOS", "REPORTER", "WH", attributed=1.0, queries=2),
        _row("BOB", "SYSADMIN", "WH", attributed=1.5, queries=1),
    ]
    metrics = [{"warehouse_name": "WH", "date": TODAY, "credits_used": 16.0}]
    summary = compute_team_costs(usage, metrics, 2.0, 7, TODAY, TEAMS)
    teams = {t.name: t for t in summary.teams}

    assert summary.configured is True
    assert summary.method == "attributed"
    assert [t.name for t in summary.teams] == [
        "Data Platform",
        "Analytics",
        "Finance",  # configured, no spend, still listed
        UNASSIGNED_TEAM,  # always last
    ]
    platform = teams["Data Platform"]
    assert platform.credits == 8.5
    assert platform.cost_usd == 17.0
    assert platform.query_count == 13
    assert platform.period_budget == 70.0
    assert platform.member_count == 2
    assert [(m.user_name, m.credits) for m in platform.members] == [
        ("DBT_SVC", 6.5),
        ("LOADER_EU", 2.0),
    ]
    assert teams["Analytics"].credits == 4.0
    assert teams["Analytics"].daily_budget is None
    assert teams["Finance"].credits == 0.0
    assert teams["Finance"].members == []
    assert teams[UNASSIGNED_TEAM].configured is False
    assert summary.unassigned_credits == 1.5
    assert summary.total_credits == 14.0
    assert summary.idle_credits == 2.5  # 16 metered - 13.5 attributed
    assert summary.series_teams == ["Data Platform", "Analytics", UNASSIGNED_TEAM]
    assert summary.daily[-1].credits == {
        "Data Platform": 8.5,
        "Analytics": 4.0,
        UNASSIGNED_TEAM: 1.5,
    }


def test_one_user_can_spend_for_two_teams_through_different_roles():
    teams = [TeamConfig(name="A", roles=["R1"]), TeamConfig(name="B", roles=["R2"])]
    usage = [
        _row("ALICE", "R1", "WH", attributed=3.0),
        _row("ALICE", "R2", "WH", attributed=1.0),
    ]
    summary = compute_team_costs(usage, [], 1.0, 7, TODAY, teams)
    assert {t.name: t.credits for t in summary.teams} == {"A": 3.0, "B": 1.0}


def test_members_use_estimates_shared_across_the_whole_warehouse_day():
    teams = [TeamConfig(name="A", users=["ALICE"])]
    usage = [
        _row("ALICE", "R", "WH", exec_ms=1000),
        _row("BOB", "R", "WH", exec_ms=3000),  # unassigned, but shares the warehouse
    ]
    metrics = [{"warehouse_name": "WH", "date": TODAY, "credits_used": 8.0}]
    summary = compute_team_costs(usage, metrics, 1.0, 7, TODAY, teams)
    teams_by_name = {t.name: t for t in summary.teams}
    assert summary.method == "estimated"
    assert teams_by_name["A"].credits == 2.0
    assert teams_by_name["A"].members[0].credits == 2.0
    assert teams_by_name[UNASSIGNED_TEAM].credits == 6.0


def test_trend_and_unassigned_hidden_when_empty():
    usage = [
        _row("DBT_SVC", "X", "WH", attributed=4.0),
        _row("DBT_SVC", "X", "WH", TODAY - timedelta(days=8), attributed=1.0),
        # the trend needs data back to the start of the previous period
        _row("DBT_SVC", "X", "WH", TODAY - timedelta(days=13), attributed=1.0),
    ]
    summary = compute_team_costs(usage, [], 1.0, 7, TODAY, TEAMS)
    platform = summary.teams[0]
    assert platform.change_pct == 100.0
    assert UNASSIGNED_TEAM not in [t.name for t in summary.teams]
    assert summary.unassigned_credits == 0.0


def test_without_teams_all_spend_is_unassigned():
    summary = compute_team_costs([_row("ALICE", "R", "WH", attributed=2.0)], [], 1.0, 7, TODAY, [])
    assert summary.configured is False
    assert [(t.name, t.credits) for t in summary.teams] == [(UNASSIGNED_TEAM, 2.0)]


# ── Config ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "teams",
    [
        [{"name": "No patterns"}],
        [{"name": "unassigned", "users": ["A"]}],
        [{"name": "Ops", "users": ["A"]}, {"name": "OPS", "roles": ["B"]}],
        [{"name": "Ops", "users": ["A"], "budget": 5}],
        [{"name": "Ops", "users": ["A"], "daily_budget": -1}],
        [{"name": " ", "users": ["A"]}],
    ],
)
def test_invalid_teams_rejected(teams):
    with pytest.raises(ValidationError):
        FrostWatchConfig(teams=teams)


def test_teams_from_environment_json(tmp_path, monkeypatch):
    monkeypatch.setenv("FROSTWATCH_TEAMS", '[{"name": "Ops", "roles": ["SYSADMIN"]}]')
    config = FrostWatchConfig(data_dir=tmp_path)
    assert [(t.name, t.roles) for t in config.teams] == [("Ops", ["SYSADMIN"])]


def test_accounts_inherit_or_replace_teams(tmp_path):
    config = FrostWatchConfig(
        data_dir=tmp_path,
        teams=[{"name": "Ops", "roles": ["SYSADMIN"]}],
        accounts=[
            {"name": "prod"},
            {"name": "eu", "teams": [{"name": "EU Analytics", "roles": ["ANALYST"]}]},
        ],
    )
    prod, eu = list_accounts(config)
    assert [t.name for t in prod.config.teams] == ["Ops"]
    assert [t.name for t in eu.config.teams] == ["EU Analytics"]


# ── API ───────────────────────────────────────────────────────────────────────


@pytest.fixture
def client(tmp_path, monkeypatch):
    config = FrostWatchConfig(
        data_dir=tmp_path,
        credits_per_dollar=2.0,
        teams=[{"name": "Analytics", "roles": ["ANALYST"], "daily_budget": 1.0}],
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
        for user, role, credits in [("ALICE", "ANALYST", 6.0), ("BOB", "SYSADMIN", 2.0)]:
            session.add(
                CachedUsage(
                    user_name=user,
                    role_name=role,
                    warehouse_name="WH",
                    date=today,
                    query_count=5,
                    execution_time_ms=1000.0,
                    cloud_services_credits=0.0,
                    attributed_credits=credits,
                    synced_at=now,
                )
            )


def test_teams_api(client):
    response = client.get("/api/teams", params={"days": 7})
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is True
    assert [(t["name"], t["credits"]) for t in body["teams"]] == [
        ("Analytics", 6.0),
        (UNASSIGNED_TEAM, 2.0),
    ]
    analytics = body["teams"][0]
    assert analytics["cost_usd"] == 12.0
    assert analytics["period_budget"] == 7.0
    assert analytics["over_budget"] is False
    assert analytics["members"][0]["user_name"] == "ALICE"
    assert body["unassigned_cost_usd"] == 4.0
    assert body["idle_credits"] == 2.0
    assert client.get("/api/teams", params={"days": 91}).status_code == 422
