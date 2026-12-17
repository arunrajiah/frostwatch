"""Optional LLM pass that explains the top Savings Advisor findings in business language.

The rule-based audit stays the source of truth: the LLM only rewrites what the
checks already found into a short note a finance or engineering lead can read.
Only finding titles, object names, evidence text and dollar estimates are sent
to the configured provider. Fix SQL is never sent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from frostwatch.analysis.advisor import AuditResult
    from frostwatch.llm.base import LLMProvider

DEFAULT_TOP_N = 5
MAX_SUMMARY_CHARS = 2000

SYSTEM_PROMPT = (
    "You are a Snowflake cost advisor writing for a finance or engineering lead who is "
    "not a Snowflake expert. Be concrete and brief. Only use the numbers you are given; "
    "never invent savings, objects or causes. Do not include SQL."
)


def _money(v: float) -> str:
    return f"${v:,.0f}" if abs(v) >= 100 else f"${v:,.2f}"


def top_findings(result: AuditResult, top_n: int = DEFAULT_TOP_N) -> list:
    """Findings with a dollar saving first (largest first), then risk-only ones."""
    ranked = sorted(
        result.findings,
        key=lambda f: (f.monthly_savings_usd <= 0, -f.monthly_savings_usd),
    )
    return ranked[: max(1, top_n)]


def build_summary_prompt(result: AuditResult, top_n: int = DEFAULT_TOP_N) -> str:
    """Prompt for the plain-English summary. Pure, so it is easy to test."""
    findings = top_findings(result, top_n)
    lines = [
        f"A read-only audit of Snowflake account {result.account or '(unnamed)'} over the "
        f"last {result.days} days found {len(result.findings)} issue(s), worth an estimated "
        f"{_money(result.monthly_savings_usd)} per month "
        f"({_money(result.annual_savings_usd)} per year) on "
        f"{_money(result.monthly_compute_spend_usd)} per month of warehouse compute.",
        "",
        f"The top {len(findings)} finding(s):",
    ]
    for i, f in enumerate(findings, 1):
        saving = (
            f"saves about {_money(f.monthly_savings_usd)}/month"
            if f.monthly_savings_usd
            else "risk or performance issue, no direct saving"
        )
        lines.append(f"{i}. {f.title} on {f.object_name} ({f.severity}, {saving}).")
        lines.append(f"   Evidence: {f.evidence}")
        lines.append(f"   Suggested fix: {f.recommendation}")
    lines += [
        "",
        "Write a short summary in plain English, under 180 words:",
        "- First sentence: the total monthly saving and what mostly drives it.",
        "- Then one bullet per finding above: what is happening and why it costs money,",
        "  in business terms, and who would usually fix it (data platform team, dbt owners,",
        "  or account admins).",
        "- End with the one change to make first.",
        "Use plain text with '-' bullets. No headings, no SQL, no markdown tables.",
    ]
    return "\n".join(lines)


async def summarize_findings(
    llm: LLMProvider, result: AuditResult, top_n: int = DEFAULT_TOP_N
) -> str:
    """Ask the configured LLM for a plain-English summary of the top findings.

    Returns an empty string when there is nothing to explain.
    """
    if not result.findings:
        return ""
    text = await llm.complete(build_summary_prompt(result, top_n), system=SYSTEM_PROMPT)
    return (text or "").strip()[:MAX_SUMMARY_CHARS]
