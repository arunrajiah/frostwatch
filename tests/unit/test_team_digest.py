"""Weekly cost digest per team, sent to each team's Slack channel."""

from __future__ import annotations

from datetime import date, timedelta

import httpx
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from frostwatch.alerts import team_digest
from frostwatch.alerts.team_digest import (
    TeamDigest,
    plan_team_digests,
    send_team_digests,
)
from frostwatch.core.config import FrostWatchConfig, TeamConfig

TODAY = date(2026, 12, 19)
HOOK_A = "https://hooks.slack.com/services/T000/B000/aaaa"
HOOK_B = "https://hooks.slack.com/services/T000/B000/bbbb"


def _row(user, role, d=TODAY, *, attributed=1.0, queries=1):
    return {
        "user_name": user,
        "role_name": role,
        "warehouse_name": "WH",
        "date": d,
        "query_count": queries,
        "execution_time_ms": 0.0,
        "cloud_services_credits": 0.0,
        "attributed_credits": attributed,
    }


def _config(tmp_path, teams):
    return FrostWatchConfig(data_dir=tmp_path, credits_per_dollar=3.0, teams=teams)


def _texts(payload):
    out = []
    for block in payload["blocks"]:
        if "text" in block:
            out.append(block["text"]["text"])
        out += [f["text"] for f in block.get("fields", [])]
        out += [e["text"] for e in block.get("elements", [])]
    return "\n".join(out)


TEAMS = [
    TeamConfig(name="Data Platform", users=["DBT_SVC"], daily_budget=1.0, slack_webhook_url=HOOK_A),
    TeamConfig(name="Analytics", roles=["ANALYST"], slack_webhook_url=HOOK_B),
    TeamConfig(name="Finance", users=["CFO"]),  # no webhook: no digest
]

USAGE = [
    _row("DBT_SVC", "TRANSFORMER", attributed=9.0, queries=12),
    _row("DBT_SVC", "TRANSFORMER", TODAY - timedelta(days=13), attributed=6.0),
    _row("ALICE", "ANALYST", attributed=3.0, queries=4),
    _row("BOB", "ANALYST", attributed=1.0, queries=2),
    _row("CFO", "FINANCE", attributed=2.0),
]
METRICS = [{"warehouse_name": "WH", "date": TODAY, "credits_used": 20.0}]


# ── Config ────────────────────────────────────────────────────────────────────


def test_team_webhook_must_be_https():
    with pytest.raises(ValidationError):
        TeamConfig(name="Ops", roles=["SYSADMIN"], slack_webhook_url="http://example.com/x")
    assert TeamConfig(name="Ops", roles=["SYSADMIN"]).slack_webhook_url == ""
    assert (
        TeamConfig(name="Ops", roles=["X"], slack_webhook_url=f"  {HOOK_A} ").slack_webhook_url
        == HOOK_A
    )


# ── Planning and content ──────────────────────────────────────────────────────


def test_only_teams_with_a_webhook_get_a_digest(tmp_path):
    digests = plan_team_digests(_config(tmp_path, TEAMS), USAGE, METRICS, today=TODAY)
    assert [(d.team, d.webhook_url) for d in digests] == [
        ("Data Platform", HOOK_A),
        ("Analytics", HOOK_B),
    ]


def test_no_webhooks_means_no_digests(tmp_path):
    teams = [TeamConfig(name="Ops", roles=["SYSADMIN"])]
    assert plan_team_digests(_config(tmp_path, teams), USAGE, METRICS, today=TODAY) == []


def test_digest_shows_cost_trend_budget_and_top_users(tmp_path):
    digests = plan_team_digests(_config(tmp_path, TEAMS), USAGE, METRICS, today=TODAY)
    platform = _texts(digests[0].payload)
    assert "FrostWatch weekly digest: Data Platform" in platform
    assert "9.00" in platform  # credits this week
    assert "$27.00" in platform  # 9 credits at $3
    assert "up 50% on the week before" in platform
    assert "over budget" in platform and ":warning:" in platform
    assert "`DBT_SVC`" in platform
    assert "Idle warehouse time is not charged to teams" in platform

    analytics = _texts(digests[1].payload)
    assert "`ALICE`" in analytics and "`BOB`" in analytics
    assert analytics.index("ALICE") < analytics.index("BOB")  # biggest spender first
    assert "budget" not in analytics.split("Top users")[0]  # no budget configured
    assert "no data for the week before" in analytics
    # Another team's users never appear in this team's digest.
    assert "DBT_SVC" not in analytics and "CFO" not in analytics


def test_team_with_no_queries_still_gets_a_digest(tmp_path):
    teams = [TeamConfig(name="Ops", roles=["SYSADMIN"], daily_budget=2.0, slack_webhook_url=HOOK_A)]
    (digest,) = plan_team_digests(_config(tmp_path, teams), USAGE, METRICS, today=TODAY)
    text = _texts(digest.payload)
    assert "No queries from this team this week." in text
    assert "within budget" in text


def test_account_label_in_digest(tmp_path):
    digests = plan_team_digests(
        _config(tmp_path, TEAMS), USAGE, METRICS, account_label="Production", today=TODAY
    )
    assert "Production, " in _texts(digests[0].payload)


def test_fallback_text_for_notifications(tmp_path):
    (digest, _) = plan_team_digests(_config(tmp_path, TEAMS), USAGE, METRICS, today=TODAY)
    assert digest.payload["text"] == "FrostWatch weekly digest: Data Platform: $27.00 this week"


def test_long_team_name_header_is_cut_to_slack_limit(tmp_path):
    teams = [TeamConfig(name="X" * 64, roles=["ANALYST"], slack_webhook_url=HOOK_A)]
    (digest,) = plan_team_digests(_config(tmp_path, teams), USAGE, METRICS, today=TODAY)
    assert len(digest.payload["blocks"][0]["text"]["text"]) <= 150


# ── Sending ───────────────────────────────────────────────────────────────────


async def test_one_failure_does_not_stop_the_others(monkeypatch):
    sent = []

    async def fake_post(url, payload):
        if url == HOOK_A:
            request = httpx.Request("POST", url)
            raise httpx.HTTPStatusError(
                "boom " + url, request=request, response=httpx.Response(404, request=request)
            )
        sent.append(url)

    monkeypatch.setattr(team_digest, "post_slack", fake_post)
    results = await send_team_digests(
        [
            TeamDigest(team="A", webhook_url=HOOK_A, payload={}),
            TeamDigest(team="B", webhook_url=HOOK_B, payload={}),
        ]
    )
    assert sent == [HOOK_B]
    assert [(r.team, r.sent) for r in results] == [("A", False), ("B", True)]
    assert results[0].error == "Slack answered HTTP 404"
    assert HOOK_A not in (results[0].error or "")  # the webhook URL is a secret


async def test_network_error_reports_type_only(monkeypatch):
    async def fake_post(url, payload):
        raise httpx.ConnectError("cannot reach " + url)

    monkeypatch.setattr(team_digest, "post_slack", fake_post)
    (result,) = await send_team_digests([TeamDigest(team="A", webhook_url=HOOK_A, payload={})])
    assert result.error == "ConnectError"


# ── CLI ───────────────────────────────────────────────────────────────────────


def test_cli_dry_run_prints_without_sending(tmp_path, monkeypatch):
    from frostwatch.cli import app

    config = _config(tmp_path, TEAMS)
    monkeypatch.setattr("frostwatch.core.config.load_config", lambda: config)

    async def no_post(url, payload):
        raise AssertionError("dry run must not send")

    monkeypatch.setattr(team_digest, "post_slack", no_post)
    result = CliRunner().invoke(app, ["team-digest", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "Data Platform" in result.output and "Analytics" in result.output
    assert "hooks.slack.com" not in result.output


def test_cli_without_webhooks_says_how_to_set_up(tmp_path, monkeypatch):
    from frostwatch.cli import app

    config = _config(tmp_path, [TeamConfig(name="Ops", roles=["SYSADMIN"])])
    monkeypatch.setattr("frostwatch.core.config.load_config", lambda: config)
    result = CliRunner().invoke(app, ["team-digest"])
    assert result.exit_code == 0
    assert "No team has a slack_webhook_url" in result.output
