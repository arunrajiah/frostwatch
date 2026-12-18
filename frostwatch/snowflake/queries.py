QUERY_HISTORY_SQL = """
SELECT
    query_id,
    warehouse_name,
    user_name,
    role_name,
    database_name,
    schema_name,
    execution_time AS execution_time_ms,
    bytes_scanned,
    partitions_scanned,
    partitions_total,
    credits_used_cloud_services AS credits_used,
    start_time,
    end_time,
    query_text,
    query_tag,
    execution_status AS status
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE DATEDIFF('day', start_time, CURRENT_TIMESTAMP) <= %(days)s
  AND execution_status = 'SUCCESS'
  AND query_type NOT IN ('SHOW', 'DESCRIBE')
ORDER BY credits_used_cloud_services DESC
LIMIT %(limit)s
"""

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

# Every query, aggregated per user, warehouse and day (failed queries still use
# warehouse time, so they are counted too).
USER_USAGE_SQL = """
SELECT
    user_name,
    COALESCE(warehouse_name, '') AS warehouse_name,
    DATE(start_time) AS usage_date,
    COUNT(*) AS query_count,
    SUM(COALESCE(execution_time, 0)) AS execution_time_ms,
    SUM(COALESCE(credits_used_cloud_services, 0)) AS cloud_services_credits
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE DATEDIFF('day', start_time, CURRENT_TIMESTAMP) <= %(days)s
  AND user_name IS NOT NULL
GROUP BY 1, 2, 3
"""

# Snowflake's own per-query compute attribution. Excludes warehouse idle time.
USER_ATTRIBUTION_SQL = """
SELECT
    user_name,
    COALESCE(warehouse_name, '') AS warehouse_name,
    DATE(start_time) AS usage_date,
    SUM(COALESCE(credits_attributed_compute, 0)) AS attributed_credits
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_ATTRIBUTION_HISTORY
WHERE DATEDIFF('day', start_time, CURRENT_TIMESTAMP) <= %(days)s
  AND user_name IS NOT NULL
GROUP BY 1, 2, 3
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
