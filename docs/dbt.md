# dbt Integration

FrostWatch provides two layers of dbt integration:

1. **Automatic model attribution**: find the dbt model behind each Snowflake query and total its cost. No setup needed in most projects.
2. **dbt Cloud deep-dive**: connect to the dbt Cloud API to get run-level metadata, cost breakdown by job and environment, spend threshold alerts, and manifest-enriched model metadata.

---

## Automatic model attribution

FrostWatch looks for the model name in two places on every query:

1. **The query comment (dbt's default).** dbt appends a JSON comment to the queries it runs on Snowflake, and FrostWatch reads the model from its `node_id`:

    ```sql
    /* {"app": "dbt", "dbt_version": "1.10.0", "profile_name": "my_project", "target_name": "prod", "node_id": "model.my_project.orders"} */
    ```

2. **The `query_tag`, if your project sets one** to JSON with the same `app` and `node_id` keys. The nested `dbt_snowflake_query_tags` wrapper is supported too. dbt does not set a `query_tag` by default, and you do not need one.

The [dbt-query-tags](https://github.com/get-select/dbt-query-tags) package works as well, because it puts `node_id` in the comment.

If no models show up, check your `dbt_project.yml`:

- `query-comment` must not be turned off, and a custom comment must keep the `app` and `node_id` keys.
- The comment must be appended, because Snowflake strips comments from the start of a query. Recent dbt-snowflake versions append by default. On older ones, set it yourself:

    ```yaml
    query-comment:
      append: true
    ```

### How the cost is calculated

A model's cost is the warehouse compute plus the cloud services credits of every query dbt ran for it, including failed ones.

- **Compute** is Snowflake's own per-query attribution (`QUERY_ATTRIBUTION_HISTORY`). It leaves out warehouse idle time, so model costs add up to less than your warehouse bill.
- **When that view has no data** for a warehouse and day, or your role cannot read it, compute is estimated: the warehouse's metered credits for the day, split by each query's share of execution time. This estimate includes idle time.
- **Recent hours can be missing.** Snowflake's usage views lag by several hours, so today's numbers rise with later syncs.
- **Cloud services** credits are counted in full. Snowflake only bills the part above 10% of your daily compute, so your invoice can be slightly lower.

### The dbt Models page

After a sync, the **dbt Models** page shows:

- **Models detected**: total number of distinct dbt models observed
- **Total credits**: Snowflake credits used across all dbt models
- **Bar chart**: top 15 models by credit consumption
- **Detail table**: credits, USD cost, query count, and average execution time per model

### Refreshing the data

```bash
frostwatch sync
# or click Sync Now in the sidebar
```

Each sync recalculates the last 30 days.

### Supported node types

Only `model` nodes are tracked. Seeds (`seed.*`), snapshots (`snapshot.*`), tests (`test.*`), and other node types are ignored.

---

## dbt Cloud integration

### Setup

Add the following to your `~/.frostwatch/config.yaml`:

```yaml
dbt_cloud_account_id: "12345"           # Your dbt Cloud account ID
dbt_cloud_api_token: "dbtc_..."         # Service token with read access
dbt_model_credit_threshold: 0.5        # Alert when a model exceeds 0.5 credits/day (0 = disabled)
```

Or via environment variables:

```bash
export FROSTWATCH_DBT_CLOUD_ACCOUNT_ID=12345
export FROSTWATCH_DBT_CLOUD_API_TOKEN=dbtc_...
export FROSTWATCH_DBT_MODEL_CREDIT_THRESHOLD=0.5
```

### Syncing dbt Cloud metadata

Trigger a one-off sync from the dbt Cloud API:

```bash
curl -X POST http://localhost:8000/api/dbt/sync-cloud
```

This pulls the last 30 days of runs, enriches them with job and environment names, and adds up the credits of the dbt model queries that started during each run. Run a FrostWatch sync first. Runs that overlap in time each count the same queries, so treat job costs as approximate if your jobs run in parallel.

### Cost breakdown by job and environment

`GET /api/dbt/jobs`: credits, cost, run count, avg duration, and last-run status per job.

`GET /api/dbt/environments`: credits, cost, run count, and distinct job count per environment.

### Spend threshold alerts

When `dbt_model_credit_threshold` is set (> 0), FrostWatch checks at the end of every Snowflake sync whether any dbt model exceeded its daily credit limit today or yesterday (yesterday is included because Snowflake's usage data arrives late). Each model gets one alert per day. Violations are stored and returned by `GET /api/dbt/threshold-alerts`.

Set a per-model threshold in your config:

```yaml
dbt_model_credit_threshold: 0.5   # flag any model that uses > 0.5 credits in a day
```

### Manifest enrichment

Upload your `manifest.json` to enrich the dbt model catalogue with owner, description, materialization type, and tags. This metadata isn't available in Snowflake's `QUERY_HISTORY`.

```bash
curl -X POST http://localhost:8000/api/dbt/manifest \
     -H "Content-Type: application/json" \
     --data-binary @target/manifest.json
```

Returns `{"models_upserted": N}`. The enriched catalogue is available at `GET /api/dbt/metadata`.

You can automate this in your dbt CI pipeline:

```yaml
# In your dbt GitHub Actions workflow, after dbt compile or dbt run:
- name: Upload manifest to FrostWatch
  run: |
    curl -X POST "${{ secrets.FROSTWATCH_URL }}/api/dbt/manifest" \
         -H "Content-Type: application/json" \
         --data-binary @target/manifest.json
```

### GitHub Actions: PR cost comments

The bundled workflow `.github/workflows/dbt-cost-comment.yml` posts a dbt model cost summary and threshold alert table as a PR comment after every dbt run.

**Setup:**

1. Add a `FROSTWATCH_URL` repository secret pointing to your FrostWatch instance.
2. Edit the `workflow_run.workflows` trigger to match the name of your dbt workflow.
3. Ensure your FrostWatch instance is reachable from GitHub Actions (or use a self-hosted runner on the same network).

The comment is edited (not duplicated) on subsequent runs using `peter-evans/create-or-update-comment`.
