import asyncio
import json

from frostwatch.analysis.advisor import AuditResult, analyze
from frostwatch.analysis.audit_report import render_html, render_json, render_markdown
from frostwatch.analysis.audit_summary import (
    build_summary_prompt,
    summarize_findings,
    top_findings,
)
from frostwatch.demo.audit_demo import demo_inputs
from frostwatch.llm.base import LLMProvider


class FakeLLM(LLMProvider):
    def __init__(self, reply: str = "- Idle warehouses cost the most.") -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    async def complete(self, prompt: str, system: str = "") -> str:
        self.calls.append((prompt, system))
        return self.reply

    def provider_name(self) -> str:
        return "fake"

    def default_model(self) -> str:
        return "fake-1"


def _demo_result() -> AuditResult:
    return analyze(demo_inputs(), days=30, credit_price=3.0, account="DEMO", demo=True)


def test_top_findings_puts_dollar_savings_first():
    result = _demo_result()
    top = top_findings(result, 3)
    assert len(top) == 3
    savings = [f.monthly_savings_usd for f in top]
    assert savings == sorted(savings, reverse=True)
    assert savings[0] > 0


def test_prompt_has_numbers_but_never_fix_sql():
    result = _demo_result()
    prompt = build_summary_prompt(result, top_n=5)
    assert "DEMO" in prompt
    assert "per month" in prompt
    for f in top_findings(result, 5):
        assert f.title in prompt
        if f.fix_sql:
            assert f.fix_sql not in prompt
    assert "ALTER WAREHOUSE" not in prompt


def test_summarize_calls_llm_and_trims():
    llm = FakeLLM(reply="  - Shorter suspend times would save most.  \n")
    text = asyncio.run(summarize_findings(llm, _demo_result()))
    assert text == "- Shorter suspend times would save most."
    assert len(llm.calls) == 1
    assert "never invent" in llm.calls[0][1]


def test_summarize_skips_llm_without_findings():
    llm = FakeLLM()
    empty = AuditResult(
        generated_at="2026-12-01T00:00:00",
        account="A",
        days=30,
        credit_price_usd=3.0,
        storage_price_per_tb_usd=23.0,
        monthly_compute_spend_usd=0.0,
        monthly_savings_usd=0.0,
        findings=[],
        skipped={},
    )
    assert asyncio.run(summarize_findings(llm, empty)) == ""
    assert llm.calls == []


def test_summary_rendered_in_reports_and_round_trips():
    result = _demo_result()
    result.executive_summary = "- Warehouse ETL_WH idles for 10 minutes after each job."
    assert "In plain English" in render_html(result)
    assert "ETL_WH idles" in render_html(result)
    assert "## In plain English" in render_markdown(result)
    restored = AuditResult.from_dict(json.loads(render_json(result)))
    assert restored.executive_summary == result.executive_summary


def test_old_stored_audits_without_summary_still_load():
    d = _demo_result().to_dict()
    d.pop("executive_summary")
    assert AuditResult.from_dict(d).executive_summary == ""
    assert "In plain English" not in render_html(AuditResult.from_dict(d))
