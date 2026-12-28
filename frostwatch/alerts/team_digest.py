"""Weekly cost digest per team, posted to each team's own Slack channel."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel

from frostwatch.alerts.slack import post_slack
from frostwatch.analysis.teams import TeamCost, TeamCostSummary, compute_team_costs
from frostwatch.core.config import FrostWatchConfig

logger = logging.getLogger(__name__)

DIGEST_DAYS = 7


class TeamDigest(BaseModel):
    team: str
    webhook_url: str
    payload: dict[str, Any]


class TeamDigestResult(BaseModel):
    team: str
    sent: bool
    error: str | None = None


def _change_text(team: TeamCost) -> str:
    if team.change_pct is None:
        return "no data for the week before"
    if team.change_pct == 0:
        return "flat on the week before"
    direction = "up" if team.change_pct > 0 else "down"
    return f"{direction} {abs(team.change_pct):.0f}% on the week before"


def _budget_text(team: TeamCost) -> str | None:
    if team.period_budget is None or team.pct_of_budget is None:
        return None
    status = "over budget" if team.over_budget else "within budget"
    return (
        f"{team.pct_of_budget:.0f}% of the {team.period_budget:,.0f} credit weekly budget "
        f"({status})"
    )


def build_team_digest(
    team: TeamCost, summary: TeamCostSummary, account_label: str | None = None
) -> dict[str, Any]:
    """Slack Block Kit payload for one team's weekly digest."""
    title = f"FrostWatch weekly digest: {team.name}"
    period = f"{summary.start_date} to {summary.end_date}"
    if account_label:
        period = f"{account_label}, {period}"

    fields = [
        {"type": "mrkdwn", "text": f"*Credits:*\n{team.credits:,.2f}"},
        {"type": "mrkdwn", "text": f"*Estimated cost:*\n${team.cost_usd:,.2f}"},
        {"type": "mrkdwn", "text": f"*Trend:*\n{_change_text(team)}"},
        {"type": "mrkdwn", "text": f"*Share of account:*\n{team.pct_of_total:.1f}%"},
    ]
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": title[:150]}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": period}]},
        {"type": "section", "fields": fields},
    ]

    budget = _budget_text(team)
    if budget:
        icon = ":warning: " if team.over_budget else ""
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": icon + budget}})

    if team.members:
        lines = [
            f"{i}. `{m.user_name}`: {m.credits:,.2f} credits (${m.cost_usd:,.2f}, "
            f"{m.pct_of_team:.0f}%)"
            for i, m in enumerate(team.members, start=1)
        ]
        blocks.append({"type": "divider"})
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "*Top users*\n" + "\n".join(lines)},
            }
        )
    else:
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "No queries from this team this week."},
            }
        )

    blocks.append(
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"{team.query_count:,} queries. Idle warehouse time is not "
                    "charged to teams. Open the Teams page in FrostWatch for details.",
                }
            ],
        }
    )
    return {"text": f"{title}: ${team.cost_usd:,.2f} this week", "blocks": blocks}


def plan_team_digests(
    config: FrostWatchConfig,
    usage: list[dict],
    warehouse_metrics: list[dict],
    account_label: str | None = None,
    today: Any = None,
) -> list[TeamDigest]:
    """One digest per team that has its own Slack webhook."""
    targets = [t for t in config.teams if t.slack_webhook_url]
    if not targets:
        return []
    summary = compute_team_costs(
        usage,
        warehouse_metrics,
        credits_per_dollar=config.credits_per_dollar,
        days=DIGEST_DAYS,
        today=today or datetime.now(UTC).date(),
        teams=config.teams,
    )
    by_name = {t.name: t for t in summary.teams}
    digests: list[TeamDigest] = []
    for cfg in targets:
        team = by_name.get(cfg.name) or TeamCost(
            name=cfg.name,
            configured=True,
            credits=0.0,
            compute_credits=0.0,
            cloud_services_credits=0.0,
            cost_usd=0.0,
            pct_of_total=0.0,
            query_count=0,
            previous_credits=None,
            change_pct=None,
            daily_budget=cfg.daily_budget,
            period_budget=None if cfg.daily_budget is None else cfg.daily_budget * DIGEST_DAYS,
            pct_of_budget=None if cfg.daily_budget is None else 0.0,
            over_budget=False,
            member_count=0,
            members=[],
        )
        digests.append(
            TeamDigest(
                team=cfg.name,
                webhook_url=cfg.slack_webhook_url,
                payload=build_team_digest(team, summary, account_label),
            )
        )
    return digests


async def send_team_digests(digests: list[TeamDigest]) -> list[TeamDigestResult]:
    """Post each digest. One team's failure does not stop the others."""
    results: list[TeamDigestResult] = []
    for d in digests:
        try:
            await post_slack(d.webhook_url, d.payload)
            results.append(TeamDigestResult(team=d.team, sent=True))
        except Exception as exc:  # noqa: BLE001 - report and carry on with the next team
            # Never put the exception text in the result: it can hold the webhook URL.
            if isinstance(exc, httpx.HTTPStatusError):
                error = f"Slack answered HTTP {exc.response.status_code}"
            else:
                error = type(exc).__name__
            logger.warning("Team digest for %s failed: %s", d.team, error)
            results.append(TeamDigestResult(team=d.team, sent=False, error=error))
    return results
