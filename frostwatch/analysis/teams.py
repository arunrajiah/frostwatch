"""Team / cost-center attribution.

Each (user, role) pair is assigned to one team by the ``teams`` rules in the
config (see :func:`assign_team`), and teams are then costed exactly like users
on the Users page: warehouse compute plus cloud services, with idle warehouse
time kept apart. Everything here is pure: rows in, models out.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from fnmatch import fnmatchcase

from pydantic import BaseModel

from frostwatch.analysis.user_costs import (
    Method,
    UserDailyPoint,
    _as_date,
    _f,
    _window,
    attribute_compute,
    compute_user_costs,
)
from frostwatch.core.config import UNASSIGNED_TEAM, TeamConfig


class TeamMember(BaseModel):
    user_name: str
    credits: float
    cost_usd: float
    pct_of_team: float


class TeamCost(BaseModel):
    name: str
    configured: bool  # False for "Unassigned"
    credits: float
    compute_credits: float
    cloud_services_credits: float
    cost_usd: float
    pct_of_total: float
    query_count: int
    previous_credits: float | None
    change_pct: float | None
    daily_budget: float | None
    period_budget: float | None
    pct_of_budget: float | None
    over_budget: bool
    member_count: int
    members: list[TeamMember]


class TeamCostSummary(BaseModel):
    days: int
    start_date: str
    end_date: str
    configured: bool  # any teams defined in the config
    method: Method
    total_credits: float
    total_cost_usd: float
    unassigned_credits: float
    unassigned_cost_usd: float
    idle_credits: float
    idle_cost_usd: float
    has_previous_period: bool
    teams: list[TeamCost]
    series_teams: list[str]
    daily: list[UserDailyPoint]


def _matches(name: str, patterns: Sequence[str]) -> bool:
    upper = name.upper()
    return any(fnmatchcase(upper, p.upper()) for p in patterns)


def assign_team(user: str, role: str, teams: Sequence[TeamConfig]) -> str:
    """Team for a query run by ``user`` under ``role``.

    A user named by a team wins over a role match, so a person or service account
    can be placed in a team whatever role they use. Within each kind, the first
    team in config order wins.
    """
    if user:
        for team in teams:
            if _matches(user, team.users):
                return team.name
    if role:
        for team in teams:
            if _matches(role, team.roles):
                return team.name
    return UNASSIGNED_TEAM


def compute_team_costs(
    usage: list[dict],
    warehouse_metrics: list[dict],
    credits_per_dollar: float,
    days: int,
    today: date,
    teams: Sequence[TeamConfig],
    top_members: int = 5,
) -> TeamCostSummary:
    """Credits and cost per team for the ``days`` days ending ``today``.

    ``usage`` rows are CachedUsage dicts. Every configured team is listed, even
    with no spend; "Unassigned" is listed when it has any.
    """
    cache: dict[tuple[str, str], str] = {}

    def team_of(row: dict) -> str:
        key = (str(row.get("user_name") or ""), str(row.get("role_name") or ""))
        if key not in cache:
            cache[key] = assign_team(key[0], key[1], teams)
        return cache[key]

    # Cost teams with the per-user summary by relabelling each row's user as its team.
    relabelled = [{**row, "user_name": team_of(row)} for row in usage]
    budgets = {t.name: t.daily_budget for t in teams if t.daily_budget is not None}
    summary = compute_user_costs(
        relabelled,
        warehouse_metrics,
        credits_per_dollar,
        days,
        today,
        user_budgets=budgets,
        series_top_n=len(teams) + 1,
        always_include=[t.name for t in teams],
    )

    # Members: per-user credits within each team. Attribute over all rows first,
    # since the execution-time estimate splits a warehouse-day across everyone.
    start, _ = _window(today, days)
    compute, _, _ = attribute_compute(usage, warehouse_metrics)
    member_credits: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for i, row in enumerate(usage):
        d = _as_date(row.get("date"))
        user = str(row.get("user_name") or "")
        if d is None or not user or not (start <= d <= today):
            continue
        member_credits[team_of(row)][user] += compute[i] + _f(row.get("cloud_services_credits"))

    configured_names = {t.name for t in teams}
    team_costs: list[TeamCost] = []
    for u in summary.users:
        if u.user_name == UNASSIGNED_TEAM and u.credits == 0 and u.query_count == 0:
            continue
        members = member_credits.get(u.user_name, {})
        ranked = sorted(members.items(), key=lambda kv: (-kv[1], kv[0]))
        team_costs.append(
            TeamCost(
                name=u.user_name,
                configured=u.user_name in configured_names,
                credits=u.credits,
                compute_credits=u.compute_credits,
                cloud_services_credits=u.cloud_services_credits,
                cost_usd=u.cost_usd,
                pct_of_total=u.pct_of_total,
                query_count=u.query_count,
                previous_credits=u.previous_credits,
                change_pct=u.change_pct,
                daily_budget=u.daily_budget,
                period_budget=u.period_budget,
                pct_of_budget=u.pct_of_budget,
                over_budget=u.over_budget,
                member_count=sum(1 for _, c in ranked if c > 0),
                members=[
                    TeamMember(
                        user_name=name,
                        credits=round(c, 4),
                        cost_usd=round(c * credits_per_dollar, 2),
                        pct_of_team=round(c / u.credits * 100, 1) if u.credits else 0.0,
                    )
                    for name, c in ranked[:top_members]
                    if c > 0
                ],
            )
        )
    # Biggest spenders first; Unassigned always last so it reads as the remainder.
    team_costs.sort(key=lambda t: (not t.configured, -t.credits, t.name))

    unassigned = next((t for t in team_costs if not t.configured), None)
    series = [t.name for t in team_costs if t.credits > 0]
    return TeamCostSummary(
        days=days,
        start_date=summary.start_date,
        end_date=summary.end_date,
        configured=bool(teams),
        method=summary.method,
        total_credits=summary.total_credits,
        total_cost_usd=summary.total_cost_usd,
        unassigned_credits=unassigned.credits if unassigned else 0.0,
        unassigned_cost_usd=unassigned.cost_usd if unassigned else 0.0,
        idle_credits=summary.idle_credits,
        idle_cost_usd=summary.idle_cost_usd,
        has_previous_period=summary.has_previous_period,
        teams=team_costs,
        series_teams=series,
        daily=[
            UserDailyPoint(date=p.date, credits={n: p.credits.get(n, 0.0) for n in series})
            for p in summary.daily
        ],
    )
