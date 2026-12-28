# Changelog

All notable changes to FrostWatch are documented here.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions follow [Semantic Versioning](https://semver.org/).

---

## [Unreleased]

## [0.7.1] - 2026-12-28

**Upgrading:** run `frostwatch sync`, then sync dbt Cloud again if you use it. dbt costs stay empty or outdated until you do. Expect them to go up, and check `dbt_model_credit_threshold`: a value tuned to the old numbers is probably too low.

### Fixed

- **dbt model, job and environment costs were far too low.** They counted only cloud services credits and left out warehouse compute. They now use Snowflake's per-query compute attribution plus cloud services, or an estimate from metered credits when that view is not available. Spend threshold alerts and the credits on the Queries page had the same problem and are fixed too.
- dbt totals now cover every dbt model query, not only those among the `snowflake_query_limit` most expensive queries.
- dbt models are found from the comment dbt appends to every query. Before, FrostWatch only read `query_tag`, which dbt does not set by default, so many projects showed no models. The docs wrongly said dbt sets it.
- Versioned dbt models show as `orders.v2` instead of `v2`.
- Threshold alerts also check yesterday, because Snowflake's usage data arrives late, and a model gets one alert per day instead of one per sync.

## [0.7.0] - 2026-12-28

Finishes the team features planned for v0.6: a weekly cost digest for each team, and a read-only mode for sharing dashboards safely.

### Added

- Read-only viewer mode. With `read_only: true` (or `FROSTWATCH_READ_ONLY`, or `serve --read-only`) every page still works, but the API refuses settings changes, syncs, report runs and LLM calls with `403`, and the UI shows a Read-only badge with those buttons disabled. It cannot be turned off from the browser. See [Securing your install](docs/security.md#read-only-viewer-mode).
- Weekly cost digest per team. Give a team a `slack_webhook_url` and it gets its own weekly Slack message with its cost, trend, budget use and top users, on the `schedule_cron` schedule. `frostwatch team-digest` sends the digests now, and `--dry-run` prints them instead. See [Teams](docs/teams.md#weekly-digest-per-team).
- `frostwatch config show` lists how many teams are configured and how many have a digest.

## [0.6.0] - 2026-12-21

This release also includes the changes listed under 0.5.2, which was not published on its own.

**Upgrading:** `frostwatch serve` now listens on `127.0.0.1` by default; pass `--host 0.0.0.0` to serve other machines, and set an access token when you do. Docker images are unaffected, but set `FROSTWATCH_AUTH_TOKEN` there too.

### Added

- **Several Snowflake accounts in one install.** Add an `accounts:` list to `config.yaml` and FrostWatch watches each account with its own database, sync and weekly digest. Accounts inherit every top-level setting and override only what differs (connection, contract price, budgets, digest channel). The dashboard gets a **Snowflake account** switcher and an **All accounts** page with cost, open anomalies, savings found and last sync side by side. API requests pick an account with the `X-FrostWatch-Account` header or `?account=`, `GET /api/accounts` returns the combined view and `POST /api/accounts/sync` syncs them all. New CLI: `frostwatch accounts`, `frostwatch sync --account NAME` and `frostwatch audit --use NAME`. An account named `default` keeps an existing install's history. Installs without an `accounts:` list work exactly as before. [Docs](docs/multi-account.md)
- **Cost per user.** A new **Users** page shows each Snowflake user's cost, share, query count, run time, busiest warehouse, change against the previous period and budget use, with a daily chart of the top spenders and a per-user breakdown by day and warehouse. Compute comes from Snowflake's own `QUERY_ATTRIBUTION_HISTORY` when readable, so warehouse idle time is shown separately instead of being charged to users; otherwise it is estimated from execution time. Sync now stores one row per user, warehouse and day covering every query, not only the 500 most expensive. New endpoints: `GET /api/users` and `GET /api/users/detail`. [Docs](docs/user-costs.md)

- **Teams and cost centers.** Map Snowflake users and roles to teams with a `teams:` list in `config.yaml` (or `FROSTWATCH_TEAMS` as JSON). Patterns are case-insensitive globs; a user match wins over a role match and the first matching team wins. A new **Teams** page shows each team's cost, share, queries, members, trend and daily budget use, with a daily chart and each team's top spenders. Spend that matches no team is shown as Unassigned. Accounts can set their own `teams:`. New endpoint: `GET /api/teams`. [Docs](docs/teams.md)

### Security

- **Optional access token for the web UI and API.** Until now, anyone who could reach a FrostWatch server could read its cost data and change its settings. Set `auth_token` (or `FROSTWATCH_AUTH_TOKEN`) and every `/api` request needs it. The browser gets a sign-in screen and a 30-day HttpOnly session cookie; scripts send `Authorization: Bearer <token>`. `frostwatch token` generates one. `GET /api/health` stays open for health checks, and the Docker images now use it. [Docs](docs/security.md)
- **`frostwatch serve` now listens on `127.0.0.1` by default**, not every interface. Pass `--host 0.0.0.0` to serve other machines; FrostWatch warns at startup when it does that without a token. The Docker image is unchanged (it already passes `--host 0.0.0.0`), so set `FROSTWATCH_AUTH_TOKEN` there.

### Fixed

- **Dashboard top users and user/role budgets undercounted spend.** They summed only cloud services credits from the 500 most expensive cached queries, leaving out warehouse compute, which is most of a user's cost. They now use the same attribution as the Users page (warehouse compute plus cloud services, over every query). Sync now stores spend per user, role, warehouse and day (taking the role from `QUERY_HISTORY`, since Snowflake's attribution view has no role column), which drives users, role budgets and teams alike. `GET /api/resource-monitors/budgets` now counts whole days: the last `days` days, today included.
- `save_config` wrote secrets to `config.yaml` as `**********`. It now writes the real values, including each account's.

## [0.5.2] - 2026-12-17

### Added

- **Plain-English summary of the top savings findings** (optional LLM pass). `frostwatch audit --explain` asks your configured LLM to explain the top five findings in business language and puts the note at the top of the HTML and Markdown reports. The Savings page has an **Explain top findings** button (`POST /api/advisor/explain`), and `advisor_llm_summary: true` writes the summary after every sync. Only finding titles, objects, evidence and dollar estimates are sent, never the fix SQL. The audit itself still needs no LLM.

### Fixed

- Saving any change on the Settings page replaced the in-memory Snowflake password, LLM API key, SMTP password, dbt Cloud token and key passphrase with the masked value `**********`, so syncs, LLM calls and email failed until the server restarted. Settings updates now keep the existing secrets.

### Security

- Upgraded `react-router-dom` to 7.18.8 (GHSA-2rq8-3rm6-2w8f, GHSA-qhgm-jj2j-75wj), which had started failing `npm audit` on main.
- Refreshed frontend build tooling: vite 8.4, `@vitejs/plugin-react` 6.3, postcss 8.5.35, autoprefixer 10.7, and `@tanstack/react-query` 5.108.

## [0.5.1] - 2026-11-09

### Added

- Savings page shows **what you fixed since the last audit** (and the monthly savings captured) plus a trend chart of open savings over time. `GET /api/advisor` now includes a `changes` block.

### Fixed

- CI type check failed because SQLAlchemy 2.1 removed its mypy plugin.
- Demo data: dashboard spend and warehouse names now match the Savings Advisor demo, so the screenshots describe one consistent account.

## [0.5.0] - 2026-11-09

### Added

- **`frostwatch audit`**: find Snowflake savings in about a minute with no server, config file, or LLM key. Prints a ranked summary and writes a shareable HTML report (or `.md` / `.json`) with a dollar estimate and fix SQL per finding. `--demo` for synthetic data, `--fail-over` for CI.
- **Savings Advisor**: 11 rule-based checks (auto-suspend, never-suspending and oversized warehouses, remote spilling, queuing, result cache misses, cloud services overage, Time Travel / Fail-safe bloat, unused tables, missing resource monitors, automatic clustering). Runs after every sync and powers the new **Savings** page, with `/api/advisor` endpoints and a downloadable report.
- **Quick Audit SQL** (`sql/frostwatch_quick_audit.sql`): the core checks as one Snowsight script, zero install.
- **Snowflake auth beyond passwords**: `snowflake_connection_name` (`~/.snowflake/connections.toml`), `snowflake_authenticator` (e.g. `externalbrowser` SSO), and key-pair (`snowflake_private_key_path`). The Snowflake connection is now reused across queries.
- `storage_price_per_tb` setting.
- Docs: Savings Advisor guide, Snowflake cost optimization checklist, hosted sample report.

### Fixed

- **Dollar amounts were too low by a factor of price squared.** Costs were computed as credits divided by `credits_per_dollar` instead of multiplied, so at the default $3/credit every USD figure (dashboard, warehouses, dbt, forecasts, resource monitor recommendations) showed one ninth of the real cost. `credits_per_dollar` is now applied as USD per credit, as documented.
- dbt Cloud run credits were divided by the credit price before being stored.

- Running `frostwatch demo` a second time crashed with `UNIQUE constraint failed: dbt_cloud_runs.run_id`. Demo data now lives in its own database (`~/.frostwatch/demo/frostwatch.db`), rebuilt on every run, so it also no longer mixes with real synced data.

### Security

- Upgraded `react-router-dom` to 7.18.4 and refreshed frontend dependencies to resolve all open npm advisories.

### Docs

- README now leads with what FrostWatch adds over Snowflake's built-in Cost Management and paid tools.
- New docs page: Chaos Genius alternative and migration guide.

## [0.4.3] - 2026-10-27

### Fixed

- `frostwatch demo` and `frostwatch serve` crashed on fresh installs with `ImportError: The SQLAlchemy asyncio module requires that the Python 'greenlet' library is installed`. SQLAlchemy 2.1 no longer pulls in `greenlet` by default, so FrostWatch now depends on `sqlalchemy[asyncio]`.
- Dashboard "Top users" chart truncated longer user names; the label column is now wider.

### Docs

- README now shows real screenshots of the Dashboard, Anomalies, and Query Explorer pages.

## [0.4.2] - 2026-08-31

### Fixed

- Docker image build failed after 0.4.1: the Python build stage ran `hatch build` before the built frontend existed, tripping the new wheel force-include. The builder stage now copies `frontend/dist` in from the frontend build stage.
- CI editable installs likewise now satisfy the force-include.

## [0.4.1] - 2026-08-31

### Fixed

- `frostwatch demo` and `frostwatch serve` crashed on startup with `sqlite3.OperationalError: unable to open database file`: the `db_path` default `Path("")` normalizes to `Path(".")`, so the fallback to `~/.frostwatch/frostwatch.db` never ran and SQLite tried to open a directory.
- `pip install frostwatch` shipped no dashboard at all: the built React frontend was never included in the wheel, so every route outside `/api` returned 404. The wheel now bundles the frontend at `frostwatch/frontend_dist`, and the app serves it from there (source checkouts still use `frontend/dist`).
- API docs are now actually at `/api/docs`, matching what the CLI banner prints (they were at the FastAPI default `/docs`).
- The API now reports the real package version instead of a hardcoded one.

## [0.4.0] - 2026-05-08

### Added
- **Resource monitor syncing**: `RESOURCE_MONITORS_SQL` fetches all monitors from `SNOWFLAKE.ACCOUNT_USAGE.RESOURCE_MONITORS`; new `ResourceMonitor` SQLite table stores quota, usage, thresholds, assigned warehouses, and owner; upserted on every sync
- **Quota recommendations** (`frostwatch/analysis/resource_monitors.py`): per-warehouse analysis using p95 daily credits over a configurable history window; recommended quota = `ceil(p95 × 30 × (1 + buffer_pct))` rounded to a clean milestone (10, 25, 50, 100, 250 … 10 000); flags existing monitors as `uncovered`, `undersized`, `oversized`, or `adequate`; priority scoring via coefficient of variation
- **DDL generation** (`generate_monitor_sql()`): renders a complete `CREATE OR REPLACE RESOURCE MONITOR … ALTER WAREHOUSE … SET RESOURCE_MONITOR` block with inline comments; immediately copy-paste ready for a Snowflake worksheet
- **Proximity alerts** (`detect_proximity_alerts()`): compares current `used_credits / credit_quota` against notify/suspend/suspend-immediately thresholds; severity bands — `critical` (within 5 pp), `high` (within 15 pp), `medium` (beyond 15 pp but threshold ahead)
- **Per-user and per-role budget tracking** (`compute_budget_usage()`): compares actual credits from `CachedQuery` against configurable daily limits (`user_credit_budgets`, `role_credit_budgets` in config); returns spend, budget, percentage used, and over-budget flag
- **New API endpoints** (`/api/resource-monitors`):
  - `GET /api/resource-monitors` — list all synced monitors
  - `GET /api/resource-monitors/recommendations` — quota recommendations with `?history_days=` and `?buffer_pct=` params
  - `GET /api/resource-monitors/generate-sql?warehouse=` — copy-paste DDL for a specific warehouse
  - `GET /api/resource-monitors/proximity-alerts` — monitors near their limits, sorted by used %
  - `GET /api/resource-monitors/budgets?days=` — per-user and per-role spend vs budget
- **New config fields**: `user_credit_budgets` and `role_credit_budgets` (dict[str, float]) for per-user/role daily credit limits
- **Demo mode enriched**: seeds 4 resource monitors with realistic usage levels — one critical (95 % used), one high (81 %), one medium (57 %), one healthy (41 %)
- **New documentation**: `docs/resource-monitors.md` — full guide on quota recommendations, DDL generation, proximity alerts, and budget tracking; `docs/api.md` extended with all 5 new endpoints
- Bump version to 0.4.0

## [0.3.0] - 2026-05-07

### Added
- **dbt Cloud integration** (`frostwatch/dbt_cloud/client.py`): async client for the dbt Cloud REST API v2; pulls runs, jobs, and environments with full pagination; `POST /api/dbt/sync-cloud` persists run metadata and attributes Snowflake credits to each run by matching dbt-tagged queries inside the run time window
- **Cost breakdown by job and environment**: `GET /api/dbt/jobs` and `GET /api/dbt/environments` aggregate credits, run counts, avg duration, and last-run status from synced dbt Cloud runs
- **dbt model spend threshold alerts**: configurable `dbt_model_credit_threshold` (credits/day per model); detected automatically at the end of every Snowflake sync; stored in new `DbtModelThresholdAlert` table; retrieved via `GET /api/dbt/threshold-alerts`
- **dbt manifest enrichment** (`frostwatch/dbt_cloud/manifest.py`): parse a `manifest.json` to extract owner, description, materialization, tags, schema, and database per model; `POST /api/dbt/manifest` upserts this into a new `DbtModelMetadata` table; `GET /api/dbt/metadata` returns the enriched catalogue
- **GitHub Actions workflow** (`.github/workflows/dbt-cost-comment.yml`): posts a dbt model cost summary + threshold alert table as a PR comment after every dbt run; uses `peter-evans/create-or-update-comment` to edit rather than duplicate
- **New DB models**: `DbtCloudRun`, `DbtModelThresholdAlert`, `DbtModelMetadata` — created automatically on first startup
- **New config fields**: `dbt_cloud_account_id`, `dbt_cloud_api_token` (secret), `dbt_model_credit_threshold`; `dbt_cloud_api_token` redacted in `save_config`
- **Demo mode enriched**: seeds 30 days of dbt Cloud runs across 3 jobs / 2 environments, 2 threshold alert examples, and manifest metadata for all 10 demo dbt models (owner, description, materialization, tags)
- Bump version to 0.3.0

## [0.2.1] - 2026-05-07

### Added
- **Partition pruning analysis** (`frostwatch/analysis/pruning.py`): detect query patterns that scan an excessive fraction of micro-partitions; groups by SQL fingerprint, computes avg pruning ratio (`partitions_scanned / partitions_total`), severity (`medium` ≥ 50 %, `high` ≥ 70 %, `critical` ≥ 90 %); small tables (< 100 avg partitions) excluded to avoid noise
- **`GET /api/insights/pruning`** endpoint: returns patterns sorted by impact (pruning ratio × total credits × executions); supports `?days=`, `?limit=`, `?min_partitions=`, `?min_ratio=`
- `partitions_scanned` and `partitions_total` columns added to `CachedQuery` (inline SQLite migration applied on first start — no manual migration needed)
- `QUERY_HISTORY_SQL` updated to fetch `partitions_scanned` and `partitions_total` from `SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY`
- Demo mode seeds realistic partition stats — 25 % of queries with poor pruning (ratio 0.65–1.0), 75 % with good pruning (0.05–0.45)
- Docs: "Partition pruning analysis" section added to `docs/insights.md`; pruning endpoint with full request/response reference added to `docs/api.md`

## [0.2.0] - 2026-05-04

### Added
- **Query fingerprinting** (`frostwatch/analysis/fingerprint.py`): normalize SQL to a canonical form (strip literals, collapse IN-lists, uppercase) and group near-identical queries by MD5 fingerprint; `build_fingerprints()` returns per-pattern stats (total/avg credits, execution count, first/last seen, top warehouse/user)
- **Week-over-week regression detection** (`detect_regressions()`): compares average per-execution credits this week vs last week per fingerprint; flags patterns that regressed beyond a configurable threshold with `medium / high / critical` severity
- **Cost forecasting** (`frostwatch/analysis/forecast.py`): per-warehouse ordinary least-squares regression over configurable history window; projects daily credits and USD cost for the next 1–30 days with trend (`up / down / stable`) and confidence (`low / medium / high`) labels
- **AI rewrite suggestions**: `POST /api/insights/rewrites` submits a `query_id` to the configured LLM and returns a structured Markdown report (optimized SQL, root cause, recommendations, estimated savings %); results are persisted and returned idempotently
- **New `/api/insights` endpoints**:
  - `GET /api/insights/fingerprints` — top query patterns by total credits (`?days=`, `?limit=`)
  - `GET /api/insights/regressions` — week-over-week cost regressions (`?threshold=`, `?limit=`)
  - `GET /api/insights/forecasts` — per-warehouse cost projections (`?days_ahead=`, `?history_days=`)
  - `POST /api/insights/rewrites` — request an AI rewrite for a query
  - `GET /api/insights/rewrites/{query_id}` — fetch a previously generated rewrite
- **`QueryRewrite` SQLite model**: persists LLM-generated rewrite suggestions; created automatically on first startup
- **Demo mode enriched**: `frostwatch demo` seeds two pre-baked AI rewrites (ML features query + MERGE query) so the Insights page is immediately useful

## [0.1.7] - 2026-05-03

### Added
- **`frostwatch demo`** CLI command: seeds the local SQLite database with 35 days of deterministic synthetic data (warehouse metrics, ~500 queries, dbt model attributions, injected anomaly spikes with LLM explanations, weekly report) and starts the server — no Snowflake account or LLM API key required
- `frostwatch/demo/seed.py`: async `seed_demo()` helper with `random.Random(42)` for reproducible data; includes weekend dips, a 6.5× TRANSFORM_WH spend spike, and realistic log-normal query execution times
- Updated README: "Try it in 30 seconds" quickstart block, `frostwatch demo` in CLI reference, `/api/dbt` in API table
- Updated ROADMAP.md to reflect shipped items through v0.1.7

## [0.1.6] - 2026-04-28

### Added
- **dbt integration**: automatically parse `query_tag` JSON set by dbt-snowflake to extract model names; `dbt_model` column added to `cached_queries` table with inline migration for existing databases
- **`GET /api/dbt`** endpoint: returns credit, cost, query count, and avg execution time broken down by dbt model name; supports `?days=` parameter
- **dbt Models page** in the web UI: summary cards, horizontal bar chart (top 15 models), full sortable table
- `dbt_model` field surfaced in `GET /api/queries` responses
- 10 unit tests for dbt query tag parsing covering flat, nested, and edge-case formats
- **MkDocs documentation site** deployed to GitHub Pages (`https://arunrajiah.github.io/frostwatch/`) with Installation, Configuration, dbt Integration, and API Reference pages
- CI workflow (`.github/workflows/docs.yml`) auto-deploys docs on every push to `main` that touches `docs/` or `mkdocs.yml`

### Security
- Redact Slack webhook URL from `GET /api/settings` response; return `slack_webhook_url_set: bool` instead of the raw secret (matching pattern used for `llm_api_key` and Snowflake password)

## [0.1.5] - 2026-04-26

### Fixed
- Snowflake client: add 30s login timeout + 60s network timeout; wrap connection errors with readable messages instead of raw tracebacks
- CORS: make allowed origins configurable via `cors_origins` config field (default keeps localhost dev origins; production deployments add their URL)

### Added
- `cors_origins` config field and `frostwatch.yaml.example` entry
- `sync_cron`, `snowflake_query_limit` documented in `frostwatch.yaml.example`

## [0.1.4] - 2026-04-26

### Changed
- README: badges, corrected clone URL, accurate LLM model names, API table, expanded Snowflake permissions

## [0.1.3] - 2026-04-26

### Fixed
- Dockerfile: copy README.md into builder stage so hatch build works after readme was added to pyproject.toml

## [0.1.2] - 2026-04-26

### Changed
- PyPI package metadata: added README, MIT license, author, keywords, and trove classifiers
- Added Changelog and Docker Image URLs to project metadata

## [0.1.0] - 2026-04-25

### Added
- Pull from `SNOWFLAKE.ACCOUNT_USAGE` (query history, warehouse metering, storage) on a configurable schedule
- Cost breakdown by warehouse, user, and query tag
- Top-N most expensive queries with full query text
- Anomaly detection: spend spike vs. rolling 21-day baseline per warehouse
- LLM-powered plain-English anomaly explanations generated per anomaly at sync time
- BYO-LLM support: Anthropic (Claude Sonnet), OpenAI (GPT-4o), Google Gemini, Ollama (local)
- Weekly digest delivery via Slack webhook and SMTP email
- Built-in APScheduler with independently configurable sync cron and report cron
- Dark-themed web UI (React 18 + TypeScript + Vite 7 + Tailwind CSS + Recharts)
- REST API (FastAPI) with endpoints for dashboard, queries, warehouses, anomalies, reports, settings, sync, and scheduler
- `POST /api/settings/test-snowflake` and `POST /api/settings/test-email` connection test endpoints
- Rate limiting on `POST /api/sync` (10 requests/minute via slowapi)
- CLI: `frostwatch serve`, `sync`, `config init`, `config show`, `version`
- Docker + docker-compose single-container deployment
- YAML config file with `FROSTWATCH_` environment variable overrides
- Async SQLite persistence (SQLAlchemy 2.0 + aiosqlite)
- Settings UI: SMTP configuration, Snowflake and SMTP connection test buttons, configurable sync schedule and query fetch limit
- Configurable `snowflake_query_limit` (default 500) passed through to Snowflake query
- Security scanning: CodeQL, Trivy, pip-audit, npm-audit, dependency-review in CI

[Unreleased]: https://github.com/arunrajiah/frostwatch/compare/v0.1.6...HEAD
[0.1.6]: https://github.com/arunrajiah/frostwatch/compare/v0.1.5...v0.1.6
[0.1.5]: https://github.com/arunrajiah/frostwatch/compare/v0.1.3...v0.1.5
[0.1.3]: https://github.com/arunrajiah/frostwatch/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/arunrajiah/frostwatch/compare/v0.1.1...v0.1.2
[0.1.0]: https://github.com/arunrajiah/frostwatch/releases/tag/v0.1.0
