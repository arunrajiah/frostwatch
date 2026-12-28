# FrostWatch Roadmap

This document describes what FrostWatch does today and where it's headed. If you want to pick up a task, open an issue and mention this roadmap item so we can coordinate.

---

## v0.1 — Bootstrap (shipped)

The minimum useful product. Gets a team from zero to "oh, *that's* where the money is going" in under 30 minutes.

- [x] Pull from `SNOWFLAKE.ACCOUNT_USAGE` (query history, warehouse metering, storage)
- [x] Cost breakdown by warehouse, user, and query tag
- [x] Top-N most expensive queries with full query text
- [x] Anomaly detection: spend spike vs. rolling 21-day baseline per warehouse
- [x] LLM-powered plain-English anomaly explanations
- [x] LLM query rewrite and warehouse right-sizing suggestions
- [x] BYO-LLM: Anthropic, OpenAI, Google Gemini, Ollama (local)
- [x] Weekly digest — Slack webhook and SMTP email
- [x] Built-in APScheduler (no external cron required)
- [x] Dark-themed web UI (React + Tailwind)
- [x] CLI: `frostwatch serve`, `sync`, `config init/show`
- [x] Docker + docker-compose deployment
- [x] YAML config + `FROSTWATCH_` env var overrides
- [x] **dbt model attribution** — parse `query_tag` JSON to map credits → dbt models (v0.1.6)
- [x] **dbt Models page** in the UI — bar chart + sortable table (v0.1.6)
- [x] **`frostwatch demo`** — 30-second try-it experience with no Snowflake account needed (v0.1.7)
- [x] **MkDocs documentation site** on GitHub Pages (v0.1.6)
- [x] **Security**: redact Slack webhook URL from settings API (v0.1.6)

---

## v0.2 — Query deep-dive (shipped)

Richer analysis of individual expensive queries.

- [x] Query fingerprinting — detect repeated / near-identical queries, surface patterns driving spend
- [x] AI rewrite suggestions — LLM reviews expensive queries, suggests rewrites, clustering keys, filter pushdowns
- [x] Partition pruning analysis — detect full-table scans that could be pruned
- [x] "Most regressed" queries week-over-week — flag patterns that became more expensive this week vs last
- [x] Cost forecasting — project per-warehouse spend using linear regression on historical metrics

---

## v0.3 — dbt integration (deeper) (shipped)

First-class support for dbt model cost attribution beyond tag parsing.

- [x] dbt Cloud integration — pull run metadata directly from dbt Cloud API
- [x] Cost breakdown by dbt invocation, job, and environment
- [x] Warning when a model crosses a configurable spend threshold
- [x] Optional: pull dbt manifest for richer model metadata (owner, description, materialization)
- [x] GitHub Actions integration — post dbt job cost summary as PR comment after each `dbt run`

---

## v0.4 — Resource monitor management (shipped)

FrostWatch helps set up Snowflake's own cost controls.

- [x] Read existing resource monitors from `RESOURCE_MONITORS` view
- [x] Recommend new resource monitors based on observed warehouse spend patterns
- [x] Generate the `CREATE RESOURCE MONITOR` SQL, ready to apply
- [x] Alert when a warehouse approaches its resource monitor limit
- [x] Per-user and per-role credit budget tracking

---

## v0.5 — Savings Advisor (shipped)

Make the first win take one minute instead of one afternoon.

- [x] `frostwatch audit`: zero-setup CLI with shareable HTML / Markdown / JSON report
- [x] 11 rule-based savings checks with dollar estimates and fix SQL (no LLM required)
- [x] Savings page in the UI, refreshed after every sync
- [x] Quick Audit SQL for Snowsight (zero install)
- [x] SSO (externalbrowser), key-pair, and connections.toml auth
- [x] Savings trend over time on the Savings page (v0.5.1)
- [x] Track which findings were fixed between audits (v0.5.1)
- [x] Optional LLM pass that explains the top findings in business language (v0.5.2)

---

## v0.6 — Multi-account and team features

Useful for platform teams managing multiple Snowflake accounts.

- [x] Multi-account support (one FrostWatch instance, N accounts, with an account switcher and an All accounts view) (v0.6.0)
- [x] Per-user cost attribution dashboard, with idle warehouse time kept separate (v0.6.0)
- [x] Team/cost-center tagging via configurable role or tag mapping (users and roles; query tags not yet)
- [x] Weekly cost digest per team, sent to different Slack channels (v0.7.0)
- [x] Read-only viewer mode (no config changes from the UI) (v0.7.0)
- [ ] SSO / OIDC authentication

---

## v0.7 — Storage and clustering

Extend beyond compute credits to storage and automatic clustering.

- [x] Time Travel / Fail-safe bloat and unused tables (via Savings Advisor, v0.5)
- [ ] Storage trend analysis (database, schema, table level)
- [ ] Automatic clustering credit breakdown by table
- [ ] Materialized view refresh cost analysis
- [ ] Recommendations for tables that would benefit from clustering keys

---

## v1.0 — Production-hardened

Ready for teams who want to run this seriously.

- [ ] PostgreSQL backend option (for high-cardinality query histories)
- [ ] Helm chart for Kubernetes
- [ ] OpenTelemetry traces from FrostWatch itself
- [ ] Alert routing: PagerDuty, OpsGenie, webhook
- [ ] Historical report archive with diff ("spend is up 12% vs last month")

---

## Ideas parking lot (not yet scoped)

- Terraform / Pulumi provider for resource monitors
- Snowpark cost tracking
- Data Sharing egress cost analysis
- VS Code extension: inline cost estimate while writing SQL
- Native Grafana data source plugin
- Snowflake Streamlit in a Snowflake app variant

---

If you want to contribute to any of these, open an issue and reference the roadmap item. We'll scope it and create a tracking issue together.
