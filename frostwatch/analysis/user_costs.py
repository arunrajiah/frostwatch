"""Per-user cost attribution.

A user is charged for two things:

* **Compute**: Snowflake's own per-query attribution (QUERY_ATTRIBUTION_HISTORY)
  when it was synced. Otherwise each warehouse-day's metered credits are split
  across users by their share of execution time on that warehouse that day.
* **Cloud services** credits, straight from QUERY_HISTORY.

With Snowflake's attribution, metered compute that no query accounts for is
warehouse idle time (running but not executing anything). It is reported on its
own rather than spread over users, because no user caused it directly. With the
execution-time estimate there is no way to tell idle time apart, so all metered
compute goes to users.

Everything here is pure: rows in, models out.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel

Method = Literal["attributed", "estimated", "mixed", "none"]

OTHER_USERS = "Other"


class UserCost(BaseModel):
    user_name: str
    credits: float
    compute_credits: float
    cloud_services_credits: float
    cost_usd: float
    pct_of_total: float
    query_count: int
    execution_hours: float
    top_warehouse: str | None
    previous_credits: float | None
    change_pct: float | None
    daily_budget: float | None
    period_budget: float | None
    pct_of_budget: float | None
    over_budget: bool


class UserDailyPoint(BaseModel):
    date: str
    credits: dict[str, float]


class UserCostSummary(BaseModel):
    days: int
    start_date: str
    end_date: str
    method: Method
    total_credits: float
    total_cost_usd: float
    idle_credits: float
    idle_cost_usd: float
    user_count: int
    has_previous_period: bool
    users: list[UserCost]
    series_users: list[str]
    daily: list[UserDailyPoint]


class UserWarehouseCost(BaseModel):
    warehouse_name: str
    credits: float
    cost_usd: float
    query_count: int
    pct_of_user: float


class UserDayCost(BaseModel):
    date: str
    compute_credits: float
    cloud_services_credits: float
    query_count: int


class UserDetail(BaseModel):
    user_name: str
    days: int
    method: Method
    credits: float
    cost_usd: float
    query_count: int
    by_warehouse: list[UserWarehouseCost]
    daily: list[UserDayCost]


# ── Attribution ───────────────────────────────────────────────────────────────


def _as_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _f(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def attribute_compute(
    usage: list[dict], warehouse_metrics: list[dict]
) -> tuple[list[float], dict[tuple[str, date], float], dict[tuple[str, date], str]]:
    """Compute credits per usage row, idle credits and method per warehouse-day.

    Returns ``(compute, idle, mode)``: ``compute[i]`` belongs to ``usage[i]``;
    ``idle`` and ``mode`` are keyed by ``(warehouse_name, date)``. A warehouse-day
    uses Snowflake's attribution only when it has some attributed credits, so
    days the attribution view has not caught up on yet (it lags by hours) fall
    back to the execution-time estimate instead of showing as all idle.
    """
    metered: dict[tuple[str, date], float] = defaultdict(float)
    for metric in warehouse_metrics:
        d = _as_date(metric.get("date"))
        wh = str(metric.get("warehouse_name") or "")
        if d is not None and wh:
            metered[(wh, d)] += _f(metric.get("credits_used"))

    groups: dict[tuple[str, date], list[int]] = defaultdict(list)
    for i, row in enumerate(usage):
        d = _as_date(row.get("date"))
        wh = str(row.get("warehouse_name") or "")
        if d is not None and wh:
            groups[(wh, d)].append(i)

    compute = [0.0] * len(usage)
    idle: dict[tuple[str, date], float] = {}
    mode: dict[tuple[str, date], str] = {}

    for key, idxs in groups.items():
        m = metered.get(key, 0.0)
        attributed = [usage[i].get("attributed_credits") for i in idxs]
        attributed_sum = sum(_f(v) for v in attributed if v is not None)
        if attributed_sum > 0:
            for i in idxs:
                compute[i] = _f(usage[i].get("attributed_credits"))
            idle[key] = max(m - attributed_sum, 0.0)
            mode[key] = "attributed"
            continue
        exec_total = sum(_f(usage[i].get("execution_time_ms")) for i in idxs)
        if exec_total > 0 and m > 0:
            for i in idxs:
                compute[i] = m * _f(usage[i].get("execution_time_ms")) / exec_total
            idle[key] = 0.0
            mode[key] = "estimated"
        else:
            idle[key] = m

    for key, m in metered.items():
        if key not in groups:
            idle[key] = m  # the warehouse ran but no user query was recorded

    return compute, idle, mode


def credits_by_name(
    usage: list[dict],
    warehouse_metrics: list[dict],
    name_col: str,
    start: date,
    end: date,
) -> dict[str, float]:
    """Compute plus cloud services credits per user or role, from ``start`` to ``end`` inclusive.

    ``usage`` rows are CachedUsage dicts; ``name_col`` is ``"user_name"`` or
    ``"role_name"``. Idle warehouse time is not included.
    """
    compute, _, _ = attribute_compute(usage, warehouse_metrics)
    totals: dict[str, float] = defaultdict(float)
    for i, row in enumerate(usage):
        d = _as_date(row.get("date"))
        name = str(row.get(name_col) or "")
        if d is None or not name or not (start <= d <= end):
            continue
        totals[name] += compute[i] + _f(row.get("cloud_services_credits"))
    return dict(totals)


def _method(modes: set[str]) -> Method:
    if modes == {"attributed"}:
        return "attributed"
    if modes == {"estimated"}:
        return "estimated"
    if modes:
        return "mixed"
    return "none"


def _window(today: date, days: int) -> tuple[date, date]:
    """First day of the current window and of the previous one (equal length)."""
    start = today - timedelta(days=days - 1)
    return start, start - timedelta(days=days)


# ── Summary ───────────────────────────────────────────────────────────────────


def compute_user_costs(
    usage: list[dict],
    warehouse_metrics: list[dict],
    credits_per_dollar: float,
    days: int,
    today: date,
    user_budgets: dict[str, float] | None = None,
    series_top_n: int = 5,
    always_include: Iterable[str] = (),
) -> UserCostSummary:
    """Per-user credits and cost for the ``days`` days ending ``today``.

    ``user_budgets`` are daily credit limits (``user_credit_budgets`` in the
    config); a user's period budget is the daily limit times ``days``. Names in
    ``user_budgets`` or ``always_include`` are listed even with no spend.
    """
    budgets = user_budgets or {}
    start, prev_start = _window(today, days)
    compute, idle, mode = attribute_compute(usage, warehouse_metrics)

    cur_compute: dict[str, float] = defaultdict(float)
    cur_cloud: dict[str, float] = defaultdict(float)
    cur_queries: dict[str, int] = defaultdict(int)
    cur_exec_ms: dict[str, float] = defaultdict(float)
    cur_by_wh: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    prev_credits: dict[str, float] = defaultdict(float)
    by_day: dict[date, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    modes: set[str] = set()
    earliest: date | None = None

    for i, row in enumerate(usage):
        d = _as_date(row.get("date"))
        user = str(row.get("user_name") or "")
        if d is None or not user or d > today:
            continue
        earliest = d if earliest is None or d < earliest else earliest
        credits = compute[i] + _f(row.get("cloud_services_credits"))
        if d >= start:
            wh = str(row.get("warehouse_name") or "")
            cur_compute[user] += compute[i]
            cur_cloud[user] += _f(row.get("cloud_services_credits"))
            cur_queries[user] += int(_f(row.get("query_count")))
            cur_exec_ms[user] += _f(row.get("execution_time_ms"))
            if wh:
                cur_by_wh[user][wh] += compute[i]
                if (wh, d) in mode:
                    modes.add(mode[(wh, d)])
            by_day[d][user] += credits
        elif d >= prev_start:
            prev_credits[user] += credits

    has_previous = earliest is not None and earliest <= prev_start
    idle_credits = sum(v for (_, d), v in idle.items() if start <= d <= today)

    totals = {u: cur_compute[u] + cur_cloud[u] for u in set(cur_compute) | set(cur_cloud)}
    for name in [*budgets, *always_include]:
        totals.setdefault(name, 0.0)  # budgeted users show up even with no spend
    total_credits = sum(totals.values())

    users: list[UserCost] = []
    for name, credits in totals.items():
        previous = round(prev_credits.get(name, 0.0), 4) if has_previous else None
        change = None
        if previous:
            change = round((credits - previous) / previous * 100, 1)
        daily_budget = budgets.get(name)
        period_budget = daily_budget * days if daily_budget is not None else None
        wh_credits = cur_by_wh.get(name, {})
        users.append(
            UserCost(
                user_name=name,
                credits=round(credits, 4),
                compute_credits=round(cur_compute.get(name, 0.0), 4),
                cloud_services_credits=round(cur_cloud.get(name, 0.0), 4),
                cost_usd=round(credits * credits_per_dollar, 2),
                pct_of_total=round(credits / total_credits * 100, 2) if total_credits else 0.0,
                query_count=cur_queries.get(name, 0),
                execution_hours=round(cur_exec_ms.get(name, 0.0) / 3_600_000, 2),
                top_warehouse=max(wh_credits, key=lambda w: wh_credits[w]) if wh_credits else None,
                previous_credits=previous,
                change_pct=change,
                daily_budget=daily_budget,
                period_budget=period_budget,
                pct_of_budget=round(credits / period_budget * 100, 1) if period_budget else None,
                over_budget=period_budget is not None and credits > period_budget,
            )
        )
    users.sort(key=lambda u: (-u.credits, u.user_name))

    series_users = [u.user_name for u in users if u.credits > 0][:series_top_n]
    in_series = set(series_users)
    has_other = any(u.credits > 0 and u.user_name not in in_series for u in users)
    daily: list[UserDailyPoint] = []
    for offset in range(days):
        d = start + timedelta(days=offset)
        point = {name: round(by_day[d].get(name, 0.0), 4) for name in series_users}
        if has_other:
            point[OTHER_USERS] = round(
                sum(v for u, v in by_day[d].items() if u not in in_series), 4
            )
        daily.append(UserDailyPoint(date=d.isoformat(), credits=point))

    return UserCostSummary(
        days=days,
        start_date=start.isoformat(),
        end_date=today.isoformat(),
        method=_method(modes),
        total_credits=round(total_credits, 4),
        total_cost_usd=round(total_credits * credits_per_dollar, 2),
        idle_credits=round(idle_credits, 4),
        idle_cost_usd=round(idle_credits * credits_per_dollar, 2),
        user_count=sum(1 for u in users if u.credits > 0 or u.query_count > 0),
        has_previous_period=has_previous,
        users=users,
        series_users=series_users + ([OTHER_USERS] if has_other else []),
        daily=daily,
    )


def compute_user_detail(
    usage: list[dict],
    warehouse_metrics: list[dict],
    credits_per_dollar: float,
    days: int,
    today: date,
    user_name: str,
) -> UserDetail | None:
    """Daily and per-warehouse breakdown for one user, or None if they had no activity."""
    start, _ = _window(today, days)
    compute, _, mode = attribute_compute(usage, warehouse_metrics)

    day_compute: dict[date, float] = defaultdict(float)
    day_cloud: dict[date, float] = defaultdict(float)
    day_queries: dict[date, int] = defaultdict(int)
    wh_credits: dict[str, float] = defaultdict(float)
    wh_queries: dict[str, int] = defaultdict(int)
    modes: set[str] = set()
    found = False

    for i, row in enumerate(usage):
        d = _as_date(row.get("date"))
        if d is None or not (start <= d <= today) or row.get("user_name") != user_name:
            continue
        found = True
        wh = str(row.get("warehouse_name") or "")
        queries = int(_f(row.get("query_count")))
        day_compute[d] += compute[i]
        day_cloud[d] += _f(row.get("cloud_services_credits"))
        day_queries[d] += queries
        if wh:
            wh_credits[wh] += compute[i]
            wh_queries[wh] += queries
            if (wh, d) in mode:
                modes.add(mode[(wh, d)])

    if not found:
        return None

    credits = sum(day_compute.values()) + sum(day_cloud.values())
    compute_total = sum(wh_credits.values())
    by_warehouse = sorted(
        (
            UserWarehouseCost(
                warehouse_name=wh,
                credits=round(c, 4),
                cost_usd=round(c * credits_per_dollar, 2),
                query_count=wh_queries[wh],
                pct_of_user=round(c / compute_total * 100, 1) if compute_total else 0.0,
            )
            for wh, c in wh_credits.items()
        ),
        key=lambda w: -w.credits,
    )
    daily = [
        UserDayCost(
            date=(start + timedelta(days=o)).isoformat(),
            compute_credits=round(day_compute.get(start + timedelta(days=o), 0.0), 4),
            cloud_services_credits=round(day_cloud.get(start + timedelta(days=o), 0.0), 4),
            query_count=day_queries.get(start + timedelta(days=o), 0),
        )
        for o in range(days)
    ]
    return UserDetail(
        user_name=user_name,
        days=days,
        method=_method(modes),
        credits=round(credits, 4),
        cost_usd=round(credits * credits_per_dollar, 2),
        query_count=sum(day_queries.values()),
        by_warehouse=by_warehouse,
        daily=daily,
    )
