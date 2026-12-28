# ── Cost per query ────────────────────────────────────────────────────────────
#
# A query costs warehouse compute plus cloud services credits. Compute is Snowflake's
# own per-query attribution (QUERY_ATTRIBUTION_HISTORY). That view lags by hours and
# needs extra privileges, so a warehouse-day with no attributed credits is estimated
# instead: its metered compute, split by each query's share of execution time. This is
# the same rule analysis.user_costs applies, so model and user costs are comparable.

_ATTRIBUTED = """
    SELECT query_id, SUM(credits_attributed_compute) AS compute_credits
    FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_ATTRIBUTION_HISTORY
    WHERE DATEDIFF('day', start_time, CURRENT_TIMESTAMP) <= %(days)s + 1
    GROUP BY query_id
"""

# Stand-in for accounts that cannot read QUERY_ATTRIBUTION_HISTORY.
_NOT_ATTRIBUTED = """
    SELECT CAST(NULL AS VARCHAR) AS query_id, CAST(0 AS FLOAT) AS compute_credits
    WHERE 1 = 0
"""

_COSTED_QUERIES = """
WITH attributed AS (__ATTRIBUTED__),
queries AS (
    SELECT
        qh.query_id,
        qh.warehouse_name,
        qh.user_name,
        qh.role_name,
        qh.database_name,
        qh.schema_name,
        COALESCE(qh.execution_time, 0) AS execution_time_ms,
        qh.bytes_scanned,
        qh.partitions_scanned,
        qh.partitions_total,
        COALESCE(qh.credits_used_cloud_services, 0) AS cloud_services_credits,
        a.compute_credits AS attributed_credits,
        qh.start_time,
        qh.end_time,
        DATE(qh.start_time) AS usage_date,
        qh.query_text,
        qh.query_tag,
        qh.query_type,
        qh.execution_status AS status
    FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY qh
    LEFT JOIN attributed a ON a.query_id = qh.query_id
    WHERE DATEDIFF('day', qh.start_time, CURRENT_TIMESTAMP) <= %(days)s
),
warehouse_days AS (
    SELECT
        warehouse_name,
        usage_date,
        SUM(execution_time_ms) AS execution_time_ms,
        SUM(COALESCE(attributed_credits, 0)) AS attributed_credits
    FROM queries
    WHERE warehouse_name IS NOT NULL
    GROUP BY warehouse_name, usage_date
),
metered AS (
    SELECT
        warehouse_name,
        DATE(start_time) AS usage_date,
        SUM(credits_used_compute) AS compute_credits
    FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY
    WHERE DATEDIFF('day', start_time, CURRENT_TIMESTAMP) <= %(days)s
    GROUP BY warehouse_name, DATE(start_time)
),
costed AS (
    SELECT
        q.*,
        q.cloud_services_credits + CASE
            WHEN wd.attributed_credits > 0 THEN COALESCE(q.attributed_credits, 0)
            WHEN wd.execution_time_ms > 0
                THEN COALESCE(m.compute_credits, 0) * q.execution_time_ms / wd.execution_time_ms
            ELSE 0
        END AS credits_used
    FROM queries q
    LEFT JOIN warehouse_days wd
        ON wd.warehouse_name = q.warehouse_name AND wd.usage_date = q.usage_date
    LEFT JOIN metered m
        ON m.warehouse_name = q.warehouse_name AND m.usage_date = q.usage_date
)
"""

_QUERY_HISTORY = """
SELECT
    query_id,
    warehouse_name,
    user_name,
    role_name,
    database_name,
    schema_name,
    execution_time_ms,
    bytes_scanned,
    partitions_scanned,
    partitions_total,
    credits_used,
    start_time,
    end_time,
    query_text,
    query_tag,
    status
FROM costed
WHERE status = 'SUCCESS'
  AND query_type NOT IN ('SHOW', 'DESCRIBE')
ORDER BY credits_used DESC
LIMIT %(limit)s
"""

# Every dbt model query (not a top-N sample; failed ones use compute too), totalled
# twice: per model and day, and per minute for matching dbt Cloud run windows. The
# model comes from a JSON query_tag, else from the comment dbt appends to each query.
# Keep the matching rules in step with api.routes.sync._extract_dbt_model.
_DBT_USAGE = """,
tagged AS (
    SELECT
        usage_date,
        DATE_TRUNC('minute', CAST(CONVERT_TIMEZONE('UTC', start_time) AS TIMESTAMP_NTZ))
            AS usage_minute,
        execution_time_ms,
        credits_used,
        TRY_PARSE_JSON(query_tag) AS tag_json,
        RIGHT(query_text, 8000) AS tail
    FROM costed
),
dbt_queries AS (
    SELECT
        usage_date,
        usage_minute,
        execution_time_ms,
        credits_used,
        COALESCE(
            CASE WHEN STARTSWITH(LOWER(tag_json:app::VARCHAR), 'dbt')
                THEN tag_json:node_id::VARCHAR END,
            CASE WHEN STARTSWITH(LOWER(tag_json:dbt_snowflake_query_tags.app::VARCHAR), 'dbt')
                THEN tag_json:dbt_snowflake_query_tags.node_id::VARCHAR END,
            CASE WHEN REGEXP_INSTR(tail, '"app": *"dbt') > 0
                THEN REGEXP_SUBSTR(tail, '"node_id": *"([^"]+)"', 1, 1, 'e', 1) END
        ) AS node_id
    FROM tagged
)
SELECT
    node_id,
    usage_date,
    usage_minute,
    COUNT(*) AS query_count,
    SUM(execution_time_ms) AS execution_time_ms,
    SUM(credits_used) AS credits_used
FROM dbt_queries
WHERE STARTSWITH(node_id, 'model.')
GROUP BY GROUPING SETS ((node_id, usage_date), (usage_minute))
"""


def _costed(select: str, attributed: bool) -> str:
    source = _ATTRIBUTED if attributed else _NOT_ATTRIBUTED
    return _COSTED_QUERIES.replace("__ATTRIBUTED__", source) + select


QUERY_HISTORY_SQL = _costed(_QUERY_HISTORY, attributed=True)
QUERY_HISTORY_ESTIMATED_SQL = _costed(_QUERY_HISTORY, attributed=False)
DBT_USAGE_SQL = _costed(_DBT_USAGE, attributed=True)
DBT_USAGE_ESTIMATED_SQL = _costed(_DBT_USAGE, attributed=False)

WAREHOUSE_METERING_SQL = """
SELECT
    warehouse_name,
    DATE(start_time) AS usage_date,
    SUM(credits_used) AS credits_used
FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY
WHERE DATEDIFF('day', start_time, CURRENT_TIMESTAMP) <= %(days)s
GROUP BY warehouse_name, DATE(start_time)
ORDER BY usage_date DESC, credits_used DESC
"""

# Every query, aggregated per user, role, warehouse and day (failed queries still
# use warehouse time, so they are counted too).
USAGE_SQL = """
SELECT
    user_name,
    COALESCE(role_name, '') AS role_name,
    COALESCE(warehouse_name, '') AS warehouse_name,
    DATE(start_time) AS usage_date,
    COUNT(*) AS query_count,
    SUM(COALESCE(execution_time, 0)) AS execution_time_ms,
    SUM(COALESCE(credits_used_cloud_services, 0)) AS cloud_services_credits
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE DATEDIFF('day', start_time, CURRENT_TIMESTAMP) <= %(days)s
  AND user_name IS NOT NULL
GROUP BY 1, 2, 3, 4
"""

# Snowflake's own per-query compute attribution (excludes warehouse idle time).
# QUERY_ATTRIBUTION_HISTORY has no role column: take each query's role from QUERY_HISTORY.
ATTRIBUTION_SQL = """
SELECT
    qa.user_name,
    COALESCE(qh.role_name, '') AS role_name,
    COALESCE(qa.warehouse_name, '') AS warehouse_name,
    DATE(qa.start_time) AS usage_date,
    SUM(COALESCE(qa.credits_attributed_compute, 0)) AS attributed_credits
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_ATTRIBUTION_HISTORY qa
JOIN SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY qh ON qh.query_id = qa.query_id
WHERE DATEDIFF('day', qa.start_time, CURRENT_TIMESTAMP) <= %(days)s
  AND DATEDIFF('day', qh.start_time, CURRENT_TIMESTAMP) <= %(days)s + 1
  AND qa.user_name IS NOT NULL
GROUP BY 1, 2, 3, 4
"""

WAREHOUSE_EVENTS_SQL = """
SELECT
    warehouse_name,
    event_name,
    event_reason,
    event_state,
    timestamp,
    user_name,
    role_name,
    cluster_number,
    query_id
FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_EVENTS_HISTORY
WHERE DATEDIFF('day', timestamp, CURRENT_TIMESTAMP) <= %(days)s
ORDER BY timestamp DESC
LIMIT 1000
"""

RESOURCE_MONITORS_SQL = """
SELECT
    name,
    credit_quota,
    used_credits,
    remaining_credits,
    level,
    frequency,
    start_time,
    end_time,
    notify_at_percentage,
    suspend_at_percentage,
    suspend_immediately_at_percentage,
    owner,
    created_on
FROM SNOWFLAKE.ACCOUNT_USAGE.RESOURCE_MONITORS
ORDER BY name
"""

STORAGE_USAGE_SQL = """
SELECT
    usage_date,
    average_stage_bytes,
    average_database_bytes,
    average_failsafe_bytes
FROM SNOWFLAKE.ACCOUNT_USAGE.STORAGE_USAGE
ORDER BY usage_date DESC
LIMIT 1
"""
